program MemoryProbe;
{$APPTYPE CONSOLE}
uses System.SysUtils;
const AllocationSize = 4 * 1024 * 1024;
var BeforeState, AllocatedState, FinalState: TMemoryManagerState; P: Pointer;
begin
  ReportMemoryLeaksOnShutdown := ParamStr(1) = 'shutdown-report';
  if ParamStr(1) = 'double-free' then
  begin
    GetMem(P, 32);
    FreeMem(P);
    try
      FreeMem(P);
      Writeln('ERROR: invalid free was not detected');
      ExitCode := 1;
    except
      on E: EInvalidPointer do
      begin Writeln('INVALID_POINTER_DETECTED'); ExitCode := 23; end;
    end;
    Exit;
  end;
  GetMemoryManagerState(BeforeState);
  GetMem(P, AllocationSize);
  FillChar(P^, AllocationSize, 42);
  GetMemoryManagerState(AllocatedState);
  if (ParamStr(1) <> 'retained') and (ParamStr(1) <> 'shutdown-report') then FreeMem(P);
  GetMemoryManagerState(FinalState);
  Writeln('ALLOCATED_DELTA=', AllocatedState.TotalAllocatedLargeBlockSize - BeforeState.TotalAllocatedLargeBlockSize);
  Writeln('RETAINED_DELTA=', FinalState.TotalAllocatedLargeBlockSize - BeforeState.TotalAllocatedLargeBlockSize);
  if AllocatedState.TotalAllocatedLargeBlockSize < BeforeState.TotalAllocatedLargeBlockSize + AllocationSize then Halt(1);
  if ParamStr(1) = 'retained' then
  begin
    if FinalState.TotalAllocatedLargeBlockSize < BeforeState.TotalAllocatedLargeBlockSize + AllocationSize then Halt(2);
    ExitCode := 23;
  end
  else if ParamStr(1) <> 'shutdown-report' then
    if FinalState.TotalAllocatedLargeBlockSize <> BeforeState.TotalAllocatedLargeBlockSize then Halt(3);
end.
