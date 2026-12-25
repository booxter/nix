{ lib }:
let
  samsung = {
    model = "Samsung SSD 990 EVO Plus 1TB";
    enduranceTB = 600;
    lifetimeYears = 5;
  };
  wd = {
    model = "WD_BLACK SN7100 1TB";
    enduranceTB = 600;
    lifetimeYears = 5;
  };
  ssd = model: serial: model // { inherit serial; };
  hdd = bay: serial: model: { inherit bay serial model; };
  chassis = {
    rows = 5;
    columns = 3;
  };

  # The chassis numbers bays down each column, starting at the top left.
  position =
    drive:
    let
      column = builtins.div (drive.bay - 1) chassis.rows;
    in
    drive
    // {
      row = drive.bay - column * chassis.rows;
      column = column + 1;
    };
  bays = map position [
    (hdd 1 "ZYD01W48" "ST24000NM000H-3KS103")
    (hdd 2 "ZXA0HG90" "ST24000NM000C-3WD103")
    (hdd 3 "ZYD0CASB" "ST24000NM000H-3KS103")
    (hdd 5 "ZYD05Z4J" "ST24000NM000H-3KS103")
    (hdd 6 "ZYD041CP" "ST24000NM000H-3KS103")
    (hdd 7 "ZXA0RKFF" "ST24000NM000C-3WD103")
    (hdd 9 "ZXA0B5K4" "ST24000NM000C-3WD103")
    (hdd 10 "ZXA0FFNN" "ST24000NM000C-3WD103")
    (hdd 11 "ZYD01W92" "ST24000NM000H-3KS103")
    (hdd 12 "ZXA0GW38" "ST24000NM000C-3WD103")
    (hdd 13 "ZYD02EQQ" "ST24000NM000H-3KS103")
    (hdd 15 "ZXA0ENE4" "ST24000NM000C-3WD103")
  ];
  hosts = {
    beast = {
      layout = chassis // {
        occupied = bayNumbers;
      };
      drives = bays ++ [ (ssd samsung "S7U5NJ0YA30791L") ];
    };
    frame.drives = [ (ssd wd "25141J800238") ];
    prx1-lab.drives = [ (ssd samsung "S7U5NJ0Y525497B") ];
    prx2-lab.drives = [ (ssd samsung "S7U5NJ0Y513752F") ];
    prx3-lab.drives = [ (ssd samsung "S7U5NJ0Y513723N") ];
  };
  serials = lib.concatMap (host: map (drive: drive.serial) host.drives) (builtins.attrValues hosts);
  bayNumbers = map (drive: drive.bay) bays;
in
assert lib.assertMsg (lib.allUnique bayNumbers) "Duplicate disk bay";
assert lib.assertMsg (lib.all (
  bay: bay > 0 && bay <= chassis.rows * chassis.columns
) bayNumbers) "Disk bay outside the chassis";
assert lib.assertMsg (lib.allUnique serials) "Disk serials must be unique across hosts";
assert lib.assertMsg (lib.all (host: host.drives != [ ]) (
  builtins.attrValues hosts
)) "Empty disk inventory";
hosts
