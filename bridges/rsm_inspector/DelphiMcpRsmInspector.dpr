program DelphiMcpRsmInspector;
{$APPTYPE CONSOLE}

uses
  System.SysUtils, System.JSON, System.Math, System.TypInfo,
  Winapi.Windows, Winapi.ShellAPI,
  DPT.Rsm.Reader, DPT.Rsm.Model;

var Arguments: TArray<string>;

procedure ReadArguments;
type TArgv = array[0..32767] of PWideChar; PArgv = ^TArgv;
var Args: PPWideChar; Count, I: Integer;
begin
  Args := CommandLineToArgvW(GetCommandLineW, Count);
  if Args = nil then RaiseLastOSError;
  try
    SetLength(Arguments, Count - 1);
    for I := 1 to Count - 1 do Arguments[I - 1] := PArgv(Args)^[I];
  finally LocalFree(HLOCAL(Args)); end;
end;

function Number(O: TJSONObject; const Name: string; Value: Int64): TJSONObject;
begin
  Result := O.AddPair(Name, TJSONNumber.Create(Value));
end;

function Inspect: TJSONObject;
var Reader: TRsmReader; Kind, Query, Name: string;
  Offset, Limit, NestedOffset, NestedLimit, I, J, Total, Matched: Integer;
  Items, Nested, Properties: TJSONArray; Item: TJSONObject;
  Proc: TRsmProc; Local: TRsmLocal; Struct: TRsmClassInfo;
  Member: TRsmClassMember; Prop: TRsmClassProperty;
  Enum: TRsmEnumDef; Element: TRsmEnumElement;
  Segment: TRsmUnitUseSegment; Ref: TRsmUnitUseRef; Source: TRsmSourceFile;
  GlobalAddress, GlobalType: UInt32; HasAddress: Boolean;
begin
  if Length(Arguments) <> 7 then raise EArgumentException.Create('Expected input, kind, query, offset, limit, nested_offset, nested_limit');
  Kind := Arguments[1];
  Query := LowerCase(Arguments[2]);
  Offset := StrToInt(Arguments[3]);
  Limit := StrToInt(Arguments[4]);
  NestedOffset := StrToInt(Arguments[5]);
  NestedLimit := StrToInt(Arguments[6]);
  if (Offset < 0) or (Limit < 1) or (Limit > 200) or (NestedOffset < 0) or
    (NestedLimit < 1) or (NestedLimit > 200) then raise EArgumentException.Create('Invalid page bounds');
  if (Kind <> 'summary') and (Kind <> 'procedures') and (Kind <> 'types') and
    (Kind <> 'enums') and (Kind <> 'imports') and (Kind <> 'sources') and
    (Kind <> 'global') then raise EArgumentException.Create('Unknown collection');
  Reader := TRsmReader.Create;
  try
    Reader.LoadFromFile(Arguments[0]);
    Result := TJSONObject.Create;
    try
      Result.AddPair('backend', 'WDDelphiTools.DPT.Rsm.Reader')
        .AddPair('kind', Kind).AddPair('query', Arguments[2]);
      Number(Result, 'procedures', Reader.Procs.Count);
      Number(Result, 'types', Reader.Classes.Count);
      Number(Result, 'enums', Reader.EnumDefs.Count);
      Number(Result, 'imports', Reader.UnitUseSegments.Count);
      Number(Result, 'sources', Reader.SourceFiles.Count);
      Result.AddPair('type_index_domains', TJSONObject.Create
        .AddPair('locals', 'RSM registry IDs').AddPair('members', 'stream type offsets')
        .AddPair('link_tokens', 'opaque linker tokens, not runtime addresses'));
      Items := TJSONArray.Create;
      Result.AddPair('items', Items);
      Number(Result, 'offset', Offset);
      Number(Result, 'limit', Limit);
      Number(Result, 'nested_offset', NestedOffset);
      Number(Result, 'nested_limit', NestedLimit);
      Total := 0;
      if Kind = 'procedures' then Total := Reader.Procs.Count
      else if Kind = 'types' then Total := Reader.Classes.Count
      else if Kind = 'enums' then Total := Reader.EnumDefs.Count
      else if Kind = 'imports' then Total := Reader.UnitUseSegments.Count
      else if Kind = 'sources' then Total := Reader.SourceFiles.Count;
      Matched := 0;
      for I := 0 to Total - 1 do
      begin
        if Kind = 'procedures' then Name := Reader.Procs[I].Name
        else if Kind = 'types' then Name := Reader.Classes[I].Name
        else if Kind = 'enums' then Name := Reader.EnumDefs[I].UnitName + '.' + Reader.EnumDefs[I].TypeName
        else if Kind = 'imports' then Name := Reader.UnitUseSegments[I].UnitName
        else Name := Reader.SourceFiles[I].SourceFile;
        if (Query <> '') and not LowerCase(Name).Contains(Query) then Continue;
        Inc(Matched);
        if (Matched <= Offset) or (Items.Count >= Limit) then Continue;
        Item := TJSONObject.Create.AddPair('name', Name);
        Items.AddElement(Item);
        Number(Item, 'index', I);
        if Kind = 'procedures' then
        begin
          Proc := Reader.Procs[I];
          Item.AddPair('declaring_unit', Reader.DeclaringUnitOfProc(I));
          Number(Item, 'segment_offset', Proc.SegmentOffset);
          Number(Item, 'size', Proc.Size);
          Number(Item, 'source_file_index', Proc.SourceFileIdx);
          Number(Item, 'stream_offset', Proc.StreamOffset);
          Nested := TJSONArray.Create;
          Item.AddPair('locals', Nested);
          J := 0;
          if Proc.Locals <> nil then J := Proc.Locals.Count;
          Number(Item, 'locals_total', J);
          if Proc.Locals <> nil then
            for J := NestedOffset to Min(Proc.Locals.Count - 1, NestedOffset + NestedLimit - 1) do
            begin
              Local := Proc.Locals[J];
              Nested.AddElement(Number(Number(Number(Number(TJSONObject.Create
                .AddPair('name', Local.Name).AddPair('kind', GetEnumName(TypeInfo(TRsmLocalKind), Ord(Local.Kind))),
                'bp_offset', Local.BpOffset), 'type_index', Local.TypeIdx),
                'register_parameter_index', Local.RegParamIdx), 'cpu_register_index', Local.CpuRegIndex));
            end;
        end
        else if Kind = 'types' then
        begin
          Struct := Reader.Classes[I];
          Item.AddPair('kind', GetEnumName(TypeInfo(TRsmStructKind), Ord(Struct.Kind)))
            .AddPair('parent_name', Struct.ParentName);
          Number(Item, 'type_index', Struct.TypeIdx);
          Number(Item, 'parent_raw_id', Struct.ParentRawId);
          Nested := TJSONArray.Create;
          Item.AddPair('members', Nested);
          J := 0;
          if Struct.Members <> nil then J := Struct.Members.Count;
          Number(Item, 'members_total', J);
          if Struct.Members <> nil then
            for J := NestedOffset to Min(Struct.Members.Count - 1, NestedOffset + NestedLimit - 1) do
            begin
              Member := Struct.Members[J];
              Nested.AddElement(Number(Number(Number(Number(Number(TJSONObject.Create.AddPair('name', Member.Name),
                'offset', Member.Offset), 'type_index', Member.TypeIdx), 'size', Member.Size),
                'primitive_type_id', Member.PrimitiveTypeId), 'pointer_target_type_index', Member.PointerTargetTypeIdx));
            end;
          Properties := TJSONArray.Create;
          Item.AddPair('properties', Properties);
          J := 0;
          if Struct.Properties <> nil then J := Struct.Properties.Count;
          Number(Item, 'properties_total', J);
          if Struct.Properties <> nil then
            for J := NestedOffset to Min(Struct.Properties.Count - 1, NestedOffset + NestedLimit - 1) do
            begin
              Prop := Struct.Properties[J];
              Properties.AddElement(Number(Number(TJSONObject.Create.AddPair('name', Prop.Name)
                .AddPair('underlying_field', Prop.UnderlyingField).AddPair('getter_name', Prop.GetterName),
                'target_id', Prop.TargetId), 'primitive_type_id', Prop.PrimitiveTypeId));
            end;
        end
        else if Kind = 'enums' then
        begin
          Enum := Reader.EnumDefs[I];
          Item.AddPair('unit', Enum.UnitName).AddPair('type_name', Enum.TypeName)
            .AddPair('synthesized', TJSONBool.Create(Enum.Synthesized));
          Nested := TJSONArray.Create;
          Item.AddPair('elements', Nested);
          J := 0;
          if Enum.Elements <> nil then J := Enum.Elements.Count;
          Number(Item, 'elements_total', J);
          if Enum.Elements <> nil then
            for J := NestedOffset to Min(Enum.Elements.Count - 1, NestedOffset + NestedLimit - 1) do
            begin
              Element := Enum.Elements[J];
              Nested.AddElement(Number(TJSONObject.Create.AddPair('name', Element.Name), 'ordinal', Element.Ordinal));
            end;
        end
        else if Kind = 'imports' then
        begin
          Segment := Reader.UnitUseSegments[I];
          Number(Item, 'stream_offset', Segment.StartOffset);
          Number(Item, 'importer_source_index', Segment.SourceFileIdx);
          Nested := TJSONArray.Create;
          Item.AddPair('references', Nested);
          J := 0;
          if Segment.Refs <> nil then J := Segment.Refs.Count;
          Number(Item, 'references_total', J);
          if Segment.Refs <> nil then
            for J := NestedOffset to Min(Segment.Refs.Count - 1, NestedOffset + NestedLimit - 1) do
            begin
              Ref := Segment.Refs[J];
              Nested.AddElement(Number(TJSONObject.Create.AddPair('name', Ref.Name)
                .AddPair('kind', GetEnumName(TypeInfo(TRsmUnitUseKind), Ord(Ref.Kind))), 'link_token', Ref.LinkToken));
            end;
        end
        else
        begin
          Source := Reader.SourceFiles[I];
          Item.AddPair('unit', Source.UnitName);
          Number(Item, 'stream_offset', Source.StartOffset);
          Number(Item, 'link_token', Source.LinkToken);
        end;
      end;
      if Kind = 'global' then
      begin
        if Query = '' then raise EArgumentException.Create('Global lookup requires an exact symbol name');
        HasAddress := Reader.TryGetGlobalVa(Arguments[2], GlobalAddress);
        GlobalType := Reader.FindGlobalTypeIdx(Arguments[2]);
        Item := TJSONObject.Create.AddPair('name', Arguments[2])
          .AddPair('has_raw_address', TJSONBool.Create(HasAddress))
          .AddPair('found', TJSONBool.Create(HasAddress or (GlobalType <> 0)));
        Number(Item, 'type_index', GlobalType);
        if HasAddress then Number(Item, 'raw_address32', GlobalAddress);
        Item.AddPair('address_domain', 'legacy 32-bit static metadata; not a verified runtime address');
        Items.AddElement(Item);
        Matched := Ord(HasAddress or (GlobalType <> 0));
      end;
      Number(Result, 'matched', Matched);
    except
      Result.Free;
      raise;
    end;
  finally
    Reader.Free;
  end;
end;

var Response: TJSONObject;
begin
  SetTextCodePage(Output, 65001);
  ExitCode := 2;
  try
    ReadArguments;
    Response := Inspect;
    try Writeln(Response.ToJSON); finally Response.Free; end;
    ExitCode := 0;
  except
    on E: Exception do
    begin
      Response := TJSONObject.Create.AddPair('error', E.ClassName + ': ' + E.Message);
      try Writeln(Response.ToJSON); finally Response.Free; end;
    end;
  end;
end.
