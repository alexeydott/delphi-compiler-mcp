unit ObjectProbe;

interface

type
  TProbe = class
  private
    FValue: Integer;
  public
    function Run: Integer;
  end;

implementation

function TProbe.Run: Integer;
var LocalValue: Integer;
begin
  FValue := 41;
  LocalValue := FValue;
  Inc(FValue); // OBJECT_STOP
  Result := FValue + LocalValue; // OBJECT_AFTER
end;

end.
