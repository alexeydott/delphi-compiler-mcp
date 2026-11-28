library ELLibrary;
uses System.SysUtils, EBase;
function ProbeFailure: Integer; stdcall;
begin
  try
    raise Exception.Create('MCP EUREKA DLL SENTINEL');
  except
    EBase.HandleException;
    Result := -7;
  end;
end;
exports ProbeFailure;
begin
end.
