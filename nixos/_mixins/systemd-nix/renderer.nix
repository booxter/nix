{ lib, systemdLib }:
let
  # Preserve assignment order (including repeated keys and resets). Refuse
  # unfamiliar syntax instead of guessing how systemd interprets it.
  parse =
    text:
    lib.foldl'
      (
        state: line:
        let
          header =
            if lib.hasPrefix "[" line && lib.hasSuffix "]" line then
              lib.removeSuffix "]" (lib.removePrefix "[" line)
            else
              null;
          directive = builtins.match "([a-zA-Z0-9-]+)=(.*)" line;
        in
        if !state.valid || lib.hasSuffix "\\" line then
          state // { valid = false; }
        else if line == "" || lib.hasPrefix "#" line || lib.hasPrefix ";" line then
          state
        else if header != null then
          state // { section = header; }
        else if state.section != null && directive != null then
          let
            key = builtins.elemAt directive 0;
            value = builtins.elemAt directive 1;
            previous = state.settings.${state.section}.${key} or [ ];
          in
          state
          // {
            settings = lib.recursiveUpdate state.settings {
              ${state.section}.${key} = previous ++ [ value ];
            };
            entries = state.entries ++ [
              {
                inherit key value;
                inherit (state) section;
                index = builtins.length previous;
              }
            ];
          }
        else
          state // { valid = false; }
      )
      {
        valid = true;
        section = null;
        settings = { };
        entries = [ ];
      }
      (lib.splitString "\n" text);

  settingsFor =
    parsed:
    lib.mapAttrs (
      _: lib.mapAttrs (_: values: if builtins.length values == 1 then builtins.head values else values)
    ) parsed.settings;
  # Reassemble using the renderer's values but retain the original order,
  # including interactions between different directives and empty resets.
  orderedText =
    original: rendered:
    (lib.foldl'
      (state: entry: {
        inherit (entry) section;
        text =
          state.text
          + lib.optionalString (state.section != entry.section) "[${entry.section}]\n"
          + "${entry.key}=${builtins.elemAt rendered.settings.${entry.section}.${entry.key} entry.index}\n";
      })
      {
        section = null;
        text = "";
      }
      original.entries
    ).text;

  convert =
    name: unit:
    let
      fallback = reason: problems: {
        inherit unit reason problems;
        rendered = false;
      };
      original = parse (builtins.unsafeDiscardStringContext unit.text);
      check = systemdLib.checkUnit name (settingsFor original);
      dropIn = systemdLib.checkDropIn name (settingsFor original);
      partial =
        (unit.overrideStrategy or "asDropinIfExists") == "asDropin"
        || (check.errors != [ ] && lib.all (problem: problem.path == [ ]) check.problems);
      result = if partial then dropIn else check;
      rendered = parse result.text;
      output = orderedText original rendered;
      paths = map (problem: problem.path) result.problems;
    in
    if !(unit.enable or true) then
      fallback "disabled" [ ]
    else if !(unit ? text) || unit.text == null || unit.text == "" then
      fallback "empty" [ ]
    else if !original.valid then
      fallback "unsupported-syntax" [ ]
    else if result.errors != [ ] then
      fallback "validation-errors" paths
    else if !rendered.valid || rendered.settings != original.settings then
      fallback "round-trip-mismatch" [ ]
    else
      {
        rendered = true;
        reason = if partial then "rendered-drop-in" else "rendered-unit";
        problems = [ ];
        unit = unit // {
          text = builtins.appendContext output (builtins.getContext unit.text);
        };
      };
in
convert
