using NetFilmx_Service.Dtos.Video;

namespace NetFilmx_Web.Services;

internal static class FilmPresentation
{
    internal static bool CanWatch(VideoCardDto video) =>
        !string.IsNullOrWhiteSpace(video.VideoUrl) && video.VideoUrl is not ("PROCESSING" or "FAILED");
}
