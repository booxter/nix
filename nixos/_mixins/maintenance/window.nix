lib: reservation:
let
  minute = builtins.div reservation.start.seconds 60;
  inherit (reservation.start) weekday;
  clock =
    value:
    let
      pad = n: lib.fixedWidthNumber 2 n;
    in
    "${pad (builtins.div value 60)}:${pad (lib.mod value 60)}";
in
{
  start = clock minute;
  end = clock (minute + reservation.durationMinutes);
  weekday =
    if weekday == null then
      null
    else
      {
        Mon = 0;
        Tue = 1;
        Wed = 2;
        Thu = 3;
        Fri = 4;
        Sat = 5;
        Sun = 6;
      }
      .${weekday};
}
