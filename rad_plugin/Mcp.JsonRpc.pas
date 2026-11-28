unit Mcp.JsonRpc;

interface

uses
  System.SysUtils, System.Classes, System.JSON, System.SyncObjs,
  System.Generics.Collections, Vcl.ExtCtrls, IdContext, IdTCPServer, IdCustomTCPServer, IdGlobal;

type
  TJsonHandler = reference to function(const Method: string; Params: TJSONObject): TJSONValue;

  TBridgeRequest = class
  public
    Method, Params, Response: string;
    Done: TEvent;
    Started, Abandoned: Boolean;
    constructor Create;
    destructor Destroy; override;
  end;

  TBridgeContext = class(TIdServerContext)
  public
    Authenticated: Boolean;
  end;

  TJsonRpcServer = class
  private
    FTcp: TIdTCPServer;
    FTimer: TTimer;
    FLock: TObject;
    FQueue: TList<TBridgeRequest>;
    FToken: string;
    FHandler: TJsonHandler;
    FEncoding: IIdTextEncoding;
    FStopping: Boolean;
    FRequestTimeout: Cardinal;
    procedure Execute(AContext: TIdContext);
    procedure Connected(AContext: TIdContext);
    procedure Tick(Sender: TObject);
    function DispatchRequest(const Method, Params: string): string;
    function GetPort: Integer;
  public
    constructor Create(const Token: string; const Handler: TJsonHandler; RequestTimeoutMs: Cardinal = 15000);
    destructor Destroy; override;
    procedure Start;
    property Port: Integer read GetPort;
  end;

implementation

constructor TBridgeRequest.Create;
begin
  inherited;
  Done := TEvent.Create(nil, True, False, '');
end;

destructor TBridgeRequest.Destroy;
begin
  Done.Free;
  inherited;
end;

constructor TJsonRpcServer.Create(const Token: string; const Handler: TJsonHandler; RequestTimeoutMs: Cardinal);
begin
  inherited Create;
  FToken := Token;
  FRequestTimeout := RequestTimeoutMs;
  FHandler := Handler;
  // IndyTextEncoding_UTF8 lazily calls GetCPInfoEx from connecting threads.
  // Use one immutable RTL adapter, prepared before the listener can accept.
  FEncoding := IndyTextEncoding(TEncoding.UTF8);
  FLock := TObject.Create;
  FQueue := TList<TBridgeRequest>.Create;
  FTcp := TIdTCPServer.Create(nil);
  FTcp.ContextClass := TBridgeContext;
  FTcp.MaxConnections := 8;
  FTcp.OnConnect := Connected;
  FTcp.OnExecute := Execute;
  with FTcp.Bindings.Add do
  begin
    IP := '127.0.0.1';
    Port := 0;
  end;
  FTimer := TTimer.Create(nil);
  FTimer.Enabled := False;
  FTimer.Interval := 15;
  FTimer.OnTimer := Tick;
end;

procedure TJsonRpcServer.Start;
begin
  FTcp.Active := True;
  FTimer.Enabled := True;
end;

function TJsonRpcServer.GetPort: Integer;
begin
  Result := FTcp.Bindings[0].Port;
end;

destructor TJsonRpcServer.Destroy;
var R: TBridgeRequest;
begin
  if Assigned(FTimer) then FTimer.Enabled := False;
  if Assigned(FLock) and Assigned(FQueue) then
  begin
    TMonitor.Enter(FLock);
    try
      FStopping := True;
      for R in FQueue do
      begin
        R.Response := '{"error":{"code":-32000,"message":"IDE bridge shutting down"}}';
        R.Done.SetEvent;
      end;
      FQueue.Clear;
    finally
      TMonitor.Exit(FLock);
    end;
  end;
  // No Synchronize/Queue callbacks can survive package unload. Waiting worker
  // threads were signalled above; they never call ToolsAPI or touch VCL.
  FTcp.Free;
  FTimer.Free;
  FQueue.Free;
  FLock.Free;
  FHandler := nil;
  inherited;
end;

procedure TJsonRpcServer.Connected(AContext: TIdContext);
begin
  AContext.Connection.IOHandler.DefStringEncoding := FEncoding;
  AContext.Connection.IOHandler.MaxLineLength := 65536;
  AContext.Connection.IOHandler.ReadTimeout := 1000;
end;

function TJsonRpcServer.DispatchRequest(const Method, Params: string): string;
var R: TBridgeRequest; FreeRequest: Boolean;
begin
  R := TBridgeRequest.Create;
  R.Method := Method;
  R.Params := Params;
  TMonitor.Enter(FLock);
  try
    if FStopping then
    begin
      R.Free;
      Exit('{"error":{"code":-32000,"message":"IDE shutting down"}}');
    end;
    if FQueue.Count >= 32 then
    begin
      R.Free;
      Exit('{"error":{"code":-32000,"message":"Bridge queue full"}}');
    end;
    FQueue.Add(R);
  finally
    TMonitor.Exit(FLock);
  end;
  R.Done.WaitFor(FRequestTimeout);
  TMonitor.Enter(FLock);
  try
    FreeRequest := True;
    if R.Done.WaitFor(0) = wrSignaled then
      Result := R.Response
    else
    begin
      if R.Started then
      begin
        R.Abandoned := True;
        FreeRequest := False;
        Result := '{"error":{"code":-32001,"message":"IDE command started but timed out; outcome unknown, do not replay"}}';
      end
      else
      begin
        FQueue.Remove(R);
        Result := '{"error":{"code":-32002,"message":"IDE main thread busy; command cancelled before execution"}}';
      end;
    end;
    if FreeRequest then R.Free;
  finally
    TMonitor.Exit(FLock);
  end;
end;

procedure TJsonRpcServer.Tick(Sender: TObject);
var R: TBridgeRequest; P, Reply: TJSONObject; Value: TJSONValue;
begin
  FTimer.Enabled := False;
  try
    TMonitor.Enter(FLock);
    try
      if FQueue.Count = 0 then Exit;
      R := FQueue[0];
      FQueue.Delete(0);
      R.Started := True;
    finally
      TMonitor.Exit(FLock);
    end;
    Reply := TJSONObject.Create;
    try
      try
        Value := TJSONObject.ParseJSONValue(R.Params);
        if not (Value is TJSONObject) then
        begin
          Value.Free;
          raise Exception.Create('params must be an object');
        end;
        P := TJSONObject(Value);
        try
          Reply.AddPair('result', FHandler(R.Method, P));
        finally
          P.Free;
        end;
      except
        on E: Exception do
          Reply.AddPair('error', TJSONObject.Create.AddPair('code', TJSONNumber.Create(-32000)).AddPair('message', E.Message));
      end;
      TMonitor.Enter(FLock);
      try
        R.Response := Reply.ToJSON;
        R.Done.SetEvent;
        if R.Abandoned then R.Free;
      finally
        TMonitor.Exit(FLock);
      end;
    finally
      Reply.Free;
    end;
  finally
    if not FStopping then FTimer.Enabled := True;
  end;
end;

procedure TJsonRpcServer.Execute(AContext: TIdContext);
var
  Line, Method, Response: string;
  V, Id: TJSONValue;
  Request, Params, Reply: TJSONObject;
begin
  Line := AContext.Connection.IOHandler.ReadLn;
  if Line = '' then Exit;
  Reply := TJSONObject.Create;
  try
    Reply.AddPair('jsonrpc', '2.0');
    V := TJSONObject.ParseJSONValue(Line);
    if not (V is TJSONObject) then
    begin
      V.Free;
      Reply.AddPair('id', TJSONNull.Create);
      Reply.AddPair('error', TJSONObject.Create.AddPair('code', TJSONNumber.Create(-32700)).AddPair('message', 'Invalid JSON object'));
    end
    else
    begin
      Request := TJSONObject(V);
      try
        Id := Request.GetValue('id');
        if Assigned(Id) then Reply.AddPair('id', Id.Clone as TJSONValue)
        else Reply.AddPair('id', TJSONNull.Create);
        Method := Request.GetValue<string>('method', '');
        V := Request.GetValue('params');
        if (Request.GetValue<string>('jsonrpc', '') <> '2.0') or (Method = '') or not Assigned(Id) or (Assigned(V) and not (V is TJSONObject)) then
          Response := '{"error":{"code":-32600,"message":"Expected JSON-RPC 2.0 request with object params and id"}}'
        else if Method = 'auth/handshake' then
        begin
          TBridgeContext(AContext).Authenticated := Assigned(V) and (TJSONObject(V).GetValue<string>('token', '') = FToken);
          if TBridgeContext(AContext).Authenticated then Response := '{"result":{"authenticated":true}}'
          else Response := '{"error":{"code":401,"message":"Unauthorized"}}';
        end
        else if not TBridgeContext(AContext).Authenticated then
          Response := '{"error":{"code":401,"message":"Authenticate first"}}'
        else
        begin
          if Assigned(V) then Response := DispatchRequest(Method, V.ToJSON)
          else Response := DispatchRequest(Method, '{}');
        end;
        Params := TJSONObject.ParseJSONValue(Response) as TJSONObject;
        try
          if Assigned(Params.GetValue('error')) then
            Reply.AddPair('error', Params.GetValue('error').Clone as TJSONValue)
          else Reply.AddPair('result', Params.GetValue('result').Clone as TJSONValue);
        finally
          Params.Free;
        end;
      finally
        Request.Free;
      end;
    end;
    AContext.Connection.IOHandler.WriteLn(Reply.ToJSON);
  finally
    Reply.Free;
  end;
end;

end.
