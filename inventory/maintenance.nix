let
  maintenance = {
    start = "03:30";
    end = "06:30";
  };
  weekdays = [
    "Mon"
    "Tue"
    "Wed"
    "Thu"
    "Fri"
    "Sat"
    "Sun"
  ];
in
{
  windows = rec {
    overnight = {
      start = "00:00";
      end = "07:00";
    };
    audiobookshelf = {
      start = "04:15";
      end = "04:45";
    };
    inherit maintenance;
    weekend = {
      start = "01:00";
      end = "08:00";
      weekdays = [
        "Sat"
        "Sun"
      ];
    };
    sunday = weekend // {
      weekdays = [ "Sun" ];
    };
  }
  // builtins.listToAttrs (
    map (day: {
      name = "maintenance-${day}";
      value = maintenance // {
        weekdays = [ day ];
      };
    }) weekdays
  );
}
