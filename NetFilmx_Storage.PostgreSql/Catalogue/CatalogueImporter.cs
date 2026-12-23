using Microsoft.EntityFrameworkCore;
using NetFilmx_Storage.Context;
using NetFilmx_Storage.Entities;

namespace NetFilmx_Storage.PostgreSql.Catalogue;

public static class CatalogueImporter
{
    public static async Task ImportAsync(NetFilmxDbContext db, CataloguePlan plan, string publicBaseUrl,
        CancellationToken cancellationToken = default)
    {
        // Reject incomplete metadata before connecting or opening a transaction.
        plan.EnsureReadyForImport();
        var origin = CataloguePlan.ValidateBaseUrl(publicBaseUrl);
        if (!db.Database.IsNpgsql()) throw new CatalogueImportException("Import requires a separate PostgreSQL database.");
        if ((await db.Database.GetPendingMigrationsAsync(cancellationToken)).Any())
            throw new CatalogueImportException("Apply the reviewed PostgreSQL migrations before importing.");

        await using var transaction = await db.Database.BeginTransactionAsync(cancellationToken);
        // Serialize bootstrap attempts and exclude ordinary catalogue/account
        // writes during the empty check and insert. The application must still
        // be offline during bootstrap; this is not a live-catalogue merge tool.
        await db.Database.ExecuteSqlRawAsync("""
            SET LOCAL lock_timeout = '5s';
            LOCK TABLE "Videos", "Series", "Categories", "Tags", "Bundles", "Users"
            IN ACCESS EXCLUSIVE MODE;
            """, cancellationToken);
        if (await db.Videos.AnyAsync(cancellationToken) || await db.Series.AnyAsync(cancellationToken) ||
            await db.Categories.AnyAsync(cancellationToken) || await db.Tags.AnyAsync(cancellationToken) ||
            await db.Bundles.AnyAsync(cancellationToken) || await db.Users.AnyAsync(cancellationToken))
            throw new CatalogueImportException("Database is not empty; nothing was imported.");

        var series = plan.Series.ToDictionary(s => s.Slug,
            s => new Series(s.Name, s.Price, s.Description), StringComparer.Ordinal);
        db.Series.AddRange(series.Values);
        foreach (var item in plan.Videos)
        {
            var video = CreateVideo(item, origin);
            if (item.SeriesSlug is not null) video.Series.Add(series[item.SeriesSlug]);
            db.Videos.Add(video);
        }
        // Database-generated identities keep sequences in step. No seed accounts,
        // network calls, object writes, deletes or upload jobs belong in this tool.
        await db.SaveChangesAsync(cancellationToken);
        await CatalogueMetadata.UpdateInTransactionAsync(db, plan, origin, apply: true, cancellationToken);
        await transaction.CommitAsync(cancellationToken);
    }

    public static async Task<int> AddFilmsAsync(NetFilmxDbContext db, CataloguePlan plan, string publicBaseUrl,
        IReadOnlyCollection<string> slugs, CancellationToken cancellationToken = default)
    {
        plan.EnsureReadyForImport();
        var origin = CataloguePlan.ValidateBaseUrl(publicBaseUrl);
        if (!db.Database.IsNpgsql()) throw new CatalogueImportException("Adding catalogue films requires PostgreSQL.");
        var selected = slugs.ToHashSet(StringComparer.Ordinal);
        var items = plan.Videos.Where(item => selected.Contains(item.Slug)).ToArray();
        if (items.Length == 0 || items.Length != slugs.Count || items.Any(item => item.SeriesSlug is not null))
            throw new CatalogueImportException("Choose distinct standalone film slugs from the embedded catalogue.");

        await using var transaction = await db.Database.BeginTransactionAsync(cancellationToken);
        await CatalogueMetadata.LockForUpdateAsync(db, cancellationToken);
        var added = 0;
        foreach (var item in items)
        {
            var candidate = CreateVideo(item, origin);
            var existing = await db.Videos.Where(video => video.VideoUrl == candidate.VideoUrl || video.Title == item.Title)
                .Select(video => new { video.VideoUrl, video.ThumbnailUrl, video.BackdropUrl })
                .ToListAsync(cancellationToken);
            if (existing.Count == 0)
            {
                db.Videos.Add(candidate);
                added++;
                continue;
            }
            if (existing.Count != 1 || existing[0].VideoUrl != candidate.VideoUrl ||
                existing[0].ThumbnailUrl != candidate.ThumbnailUrl || existing[0].BackdropUrl != candidate.BackdropUrl)
                throw new CatalogueImportException($"Existing catalogue entry conflicts with '{item.Slug}'.");
        }
        await db.SaveChangesAsync(cancellationToken);
        await CatalogueMetadata.UpdateInTransactionAsync(db, plan, origin, apply: true, cancellationToken, selected);
        await transaction.CommitAsync(cancellationToken);
        return added;
    }

    private static Video CreateVideo(CatalogueVideo item, Uri origin)
    {
        var video = new Video(item.Title, item.Description, item.Price,
            new Uri(origin, item.PlaybackObjectKey!).AbsoluteUri,
            new Uri(origin, item.PosterObjectKey).AbsoluteUri)
        {
            ReleaseYear = item.ReleaseYear,
            BackdropUrl = item.BackdropObjectKey is null ? null : new Uri(origin, item.BackdropObjectKey).AbsoluteUri
        };
        foreach (var track in item.Subtitles ?? [])
            video.Subtitles.Add(new VideoSubtitle(track.TrackKey, track.Language, track.Label,
                new Uri(origin, track.ObjectKey!).AbsoluteUri, track.Position));
        return video;
    }
}
