using NzbDrone.Core.History;
using NzbDrone.Core.Music;
using NzbDrone.Core.Parser;

// The artist and work recur on unrelated recordings with identical album titles.
var artist = new Artist { Name = "Jean Sibelius" };
var album = new Album { Title = "Violin Concertos", ReleaseDate = new DateTime(2018, 1, 1) };
const string title = "Jean Sibelius & Magnus Lindberg: Violin Concertos - Lisa Batiashvili, Finnish Radio Symphony Orchestra";
var parsed = Parser.ParseAlbumTitleWithSearchCriteria(title + " (2007) [FLAC|Lossless]", artist, [album]);
var matcher = new AlbumYearMatcher();
if (parsed?.ReleaseYear != 2007 || matcher.Match(album, parsed.ReleaseYear).IsMatch)
{
    throw new Exception("Search accepted a different recording");
}

album.ReleaseDate = new DateTime(2007, 1, 1);
if (!matcher.Match(album, parsed.ReleaseYear).IsMatch ||
    Parser.ParseAlbumTitleWithSearchCriteria(title, artist, [album]) is not { ReleaseYear: null })
{
    throw new Exception("Search lost a matching or undated release");
}

EntityHistory Grab(int albumId, int seconds, string group = null)
{
    var row = new EntityHistory
    {
        DownloadId = "same-download",
        SourceTitle = title,
        ArtistId = 1,
        AlbumId = albumId,
        EventType = EntityHistoryEventType.Grabbed,
        Date = DateTime.UnixEpoch.AddSeconds(seconds)
    };
    if (group != null)
    {
        row.Data.Add("repairrGrabId", group);
    }
    return row;
}

var latest = Grab(4, 3600);
if (latest.IsSameGrab(Grab(1, 0)) || !latest.IsSameGrab(Grab(3, 3599)))
{
    throw new Exception("Legacy history merged separate searches or split a multi-album grab");
}

var current = Grab(5, 3600, "current");
if (current.IsSameGrab(latest) || current.IsSameGrab(Grab(6, 3600, "previous")) ||
    !current.IsSameGrab(Grab(7, 3590, "current")))
{
    throw new Exception("A shared download ID or timestamp overrode the grab identity");
}
