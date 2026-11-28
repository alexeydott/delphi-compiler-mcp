unit Tests.BridgeTransport;
interface
uses
  System.SysUtils, System.Classes, System.JSON, System.Threading,
  System.SyncObjs, DUnitX.TestFramework, Mcp.JsonRpc;
type
  [TestFixture]
  TBridgeTransportTests = class
  private
    FServer: TJsonRpcServer;
    FCalls: Integer;
    function Exchange(const Lines: array of string; Pump: Boolean = True): TArray<string>;
    function Request(const Method: string; const Params: string = '{}'): string;
    function Auth: string;
  public
    [Setup] procedure Setup;
    [TearDown] procedure TearDown;
    [Test] procedure Authentication_RequiredBeforeAnyHandler;
    [Test] procedure Authentication_WrongThenCorrect_ConnectionReusable;
    [Test] procedure Request_NumericIdAndUnicode_Preserved;
    [Test] procedure Request_StringId_Preserved;
    [Test] procedure InvalidJson_ThenValidRequest_Recovers;
    [Test] procedure InvalidProtocolAndParams_HandlerNotCalled;
    [Test] procedure HandlerException_ThenValidRequest_Recovers;
    [Test] procedure TimeoutBeforeDispatch_CancelledWithoutLaterMutation;
    [Test] procedure Bind_OnlyLoopback_IndependentDynamicPorts;
    [Test] procedure RepeatedStartStop_NoStaleMainThreadCallbacks;
  end;
implementation
uses
  Winapi.Windows, Vcl.Forms, IdTCPClient, IdGlobal;

procedure TBridgeTransportTests.Setup;
begin
  FCalls := 0;
  FServer := TJsonRpcServer.Create('test-secret',
    function(const Method: string; Params: TJSONObject): TJSONValue
    begin
      Inc(FCalls);
      if Method = 'fail' then raise EInvalidOpException.Create('expected handler failure');
      Result := TJSONObject.Create.AddPair('echo', Params.Clone as TJSONValue)
        .AddPair('main_thread', TJSONBool.Create(GetCurrentThreadId = MainThreadID));
    end, 200);
  FServer.Start;
end;

procedure TBridgeTransportTests.TearDown;
begin
  FreeAndNil(FServer);
end;

function TBridgeTransportTests.Auth: string;
begin
  Result := Request('auth/handshake', '{"token":"test-secret"}');
end;

function TBridgeTransportTests.Request(const Method, Params: string): string;
begin
  Result := '{"jsonrpc":"2.0","id":42,"method":"' + Method + '","params":' + Params + '}';
end;

function TBridgeTransportTests.Exchange(const Lines: array of string; Pump: Boolean): TArray<string>;
var Task: ITask; Worker: TProc; Done: TEvent; Responses, Messages: TArray<string>;
  Failure: string; I, Port: Integer; Deadline: UInt64;
begin
  SetLength(Messages, Length(Lines));
  for I := 0 to High(Lines) do Messages[I] := Lines[I];
  SetLength(Responses, Length(Lines));
  Done := TEvent.Create(nil, True, False, '');
  Port := FServer.Port;
  Worker :=
    procedure
    var Client: TIdTCPClient; J: Integer;
    begin
      try
        Client := TIdTCPClient.Create(nil);
        try
          Client.Host := '127.0.0.1';
          Client.Port := Port;
          Client.ConnectTimeout := 1000;
          Client.ReadTimeout := 2000;
          Client.Connect;
          Client.IOHandler.DefStringEncoding := IndyTextEncoding_UTF8;
          for J := 0 to High(Messages) do
          begin
            Client.IOHandler.WriteLn(Messages[J]);
            Responses[J] := Client.IOHandler.ReadLn;
          end;
        finally
          Client.Free;
        end;
      except
        on E: Exception do Failure := E.ClassName + ': ' + E.Message;
      end;
      Done.SetEvent;
    end;
  Task := TTask.Run(Worker);
  try
    Deadline := GetTickCount64 + 5000;
    while Done.WaitFor(1) <> wrSignaled do
    begin
      if Pump then Application.ProcessMessages;
      if GetTickCount64 > Deadline then raise Exception.Create('Worker did not finish');
    end;
    Task.Wait;
    if Failure <> '' then raise Exception.Create(Failure);
    Result := Responses;
  finally
    Task.Wait(5000);
    Done.Free;
  end;
end;

procedure TBridgeTransportTests.Authentication_RequiredBeforeAnyHandler;
var R: TArray<string>;
begin
  R := Exchange([Request('mutate')]);
  Assert.IsTrue(R[0].Contains('401'));
  Assert.AreEqual(0, FCalls);
end;

procedure TBridgeTransportTests.Authentication_WrongThenCorrect_ConnectionReusable;
var R: TArray<string>;
begin
  R := Exchange([Request('auth/handshake', '{"token":"wrong"}'), Request('mutate'), Auth, Request('echo')]);
  Assert.IsTrue(R[0].Contains('401'));
  Assert.IsTrue(R[1].Contains('401'));
  Assert.IsTrue(R[2].Contains('"authenticated":true'));
  Assert.IsTrue(R[3].Contains('"result"'));
  Assert.AreEqual(1, FCalls);
end;

procedure TBridgeTransportTests.Request_NumericIdAndUnicode_Preserved;
var R: TArray<string>; O: TJSONObject;
begin
  R := Exchange([Auth, Request('echo', '{"text":"Привет C:\\Карта\\file.pas"}')]);
  O := TJSONObject.ParseJSONValue(R[1]) as TJSONObject;
  try
    Assert.IsTrue(O.GetValue('id') is TJSONNumber);
    Assert.AreEqual(42, O.GetValue<Integer>('id'));
    Assert.AreEqual('Привет C:\Карта\file.pas', O.GetValue<string>('result.echo.text'), False);
    Assert.IsTrue(O.GetValue<Boolean>('result.main_thread'));
  finally O.Free; end;
end;

procedure TBridgeTransportTests.Request_StringId_Preserved;
var R: TArray<string>; O: TJSONObject;
begin
  R := Exchange([Auth, '{"jsonrpc":"2.0","id":"request-42","method":"echo","params":{}}']);
  O := TJSONObject.ParseJSONValue(R[1]) as TJSONObject;
  try Assert.AreEqual('request-42', O.GetValue<string>('id'), False);
  finally O.Free; end;
end;

procedure TBridgeTransportTests.InvalidJson_ThenValidRequest_Recovers;
var R: TArray<string>;
begin
  R := Exchange(['{invalid', '[]', Auth, Request('echo')]);
  Assert.IsTrue(R[0].Contains('-32700'));
  Assert.IsTrue(R[1].Contains('-32700'));
  Assert.IsTrue(R[3].Contains('"result"'));
  Assert.AreEqual(1, FCalls);
end;

procedure TBridgeTransportTests.InvalidProtocolAndParams_HandlerNotCalled;
var R: TArray<string>;
begin
  R := Exchange([Auth, '{"jsonrpc":"1.0","id":1,"method":"echo"}',
    '{"jsonrpc":"2.0","id":1,"method":"echo","params":[]}']);
  Assert.IsTrue(R[1].Contains('-32600'));
  Assert.IsTrue(R[2].Contains('-32600'));
  Assert.AreEqual(0, FCalls);
end;

procedure TBridgeTransportTests.HandlerException_ThenValidRequest_Recovers;
var R: TArray<string>;
begin
  R := Exchange([Auth, Request('fail'), Request('echo')]);
  Assert.IsTrue(R[1].Contains('expected handler failure'));
  Assert.IsTrue(R[2].Contains('"result"'));
  Assert.AreEqual(2, FCalls);
end;

procedure TBridgeTransportTests.TimeoutBeforeDispatch_CancelledWithoutLaterMutation;
var R: TArray<string>; Deadline: UInt64;
begin
  R := Exchange([Auth, Request('mutate')], False);
  Assert.IsTrue(R[1].Contains('-32002'));
  Assert.AreEqual(0, FCalls);
  Deadline := GetTickCount64 + 50;
  repeat Application.ProcessMessages until GetTickCount64 > Deadline;
  Assert.AreEqual(0, FCalls, 'Timed-out request executed later');
end;

procedure TBridgeTransportTests.Bind_OnlyLoopback_IndependentDynamicPorts;
var Other: TJsonRpcServer; R: TArray<string>;
begin
  Other := TJsonRpcServer.Create('other',
    function(const Method: string; Params: TJSONObject): TJSONValue
    begin Result := TJSONObject.Create; end);
  try
    Other.Start;
    Assert.IsTrue(FServer.Port > 0);
    Assert.IsTrue(Other.Port > 0);
    Assert.IsTrue(FServer.Port <> Other.Port);
    R := Exchange([Auth]);
    Assert.IsTrue(R[0].Contains('authenticated'));
  finally Other.Free; end;
end;

procedure TBridgeTransportTests.RepeatedStartStop_NoStaleMainThreadCallbacks;
var I: Integer; R: TArray<string>;
begin
  for I := 1 to 5 do
  begin
    R := Exchange([Auth, Request('echo')]);
    Assert.IsTrue(R[1].Contains('"main_thread":true'));
    FreeAndNil(FServer);
    Application.ProcessMessages;
    Setup;
  end;
  Assert.AreEqual(0, FCalls);
end;

initialization
  TDUnitX.RegisterTestFixture(TBridgeTransportTests);
end.
