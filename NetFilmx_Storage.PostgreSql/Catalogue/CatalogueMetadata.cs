using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.EntityFrameworkCore;
using NetFilmx_Storage.Context;
using NetFilmx_Storage.Entities;

namespace NetFilmx_Storage.PostgreSql.Catalogue;

public static class CatalogueMetadata
{
    public static async Task<Report> UpdateAsync(NetFilmxDbContext db, CataloguePlan plan, string publicBaseUrl,
        bool apply, CancellationToken cancellationToken = default)
    {
        if (!db.Database.IsNpgsql()) throw new CatalogueImportException("Catalogue metadata requires PostgreSQL.");
        var origin = CataloguePlan.ValidateBaseUrl(publicBaseUrl);
        plan.Validate();
        if (plan.Videos.Any(video => video.PlaybackObjectKey is null))
            throw new CatalogueImportException("Catalogue has pending playback derivatives.");

        await using var transaction = await db.Database.BeginTransactionAsync(cancellationToken);
        if (apply)
            await LockForUpdateAsync(db, cancellationToken);
        else
        {
            await db.Database.ExecuteSqlRawAsync("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY;",
                cancellationToken);
        }

        var report = await UpdateInTransactionAsync(db, plan, origin, apply, cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return report;
    }

    internal static Task<int> LockForUpdateAsync(NetFilmxDbContext db, CancellationToken cancellationToken) =>
        db.Database.ExecuteSqlRawAsync("""
            SET LOCAL lock_timeout = '5s';
            LOCK TABLE "Videos", "Categories", "CategoryTranslations", "VideoCategory"
            IN SHARE ROW EXCLUSIVE MODE;
            """, cancellationToken);

    internal static async Task<Report> UpdateInTransactionAsync(NetFilmxDbContext db, CataloguePlan plan, Uri origin,
        bool apply, CancellationToken cancellationToken, IReadOnlySet<string>? selected = null)
    {
        using var stream = typeof(CatalogueMetadata).Assembly.GetManifestResourceStream(
            "NetFilmx_Storage.PostgreSql.Catalogue.retained-film-metadata.json")!;
        var metadata = JsonSerializer.Deserialize<EditorialData>(stream, new JsonSerializerOptions(JsonSerializerDefaults.Web)
        {
            UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow
        }) ?? throw new CatalogueImportException("Missing film metadata.");
        if (!metadata.Films.Keys.ToHashSet(StringComparer.Ordinal).SetEquals(plan.Videos.Select(video => video.Slug)))
            throw new CatalogueImportException("Film metadata and catalogue slugs differ.");

        var urls = plan.Videos.Where(video => selected is null || selected.Contains(video.Slug)).ToDictionary(video => video.Slug,
            video => new Uri(origin, video.PlaybackObjectKey!).AbsoluteUri, StringComparer.Ordinal);
        var playbackUrls = urls.Values.ToArray();
        var videoQuery = db.Videos.Where(video => playbackUrls.Contains(video.VideoUrl)).Include(video => video.Categories);
        var candidates = await (apply ? videoQuery : videoQuery.AsNoTracking()).ToListAsync(cancellationToken);
        var matches = candidates.ToLookup(video => video.VideoUrl, StringComparer.Ordinal);
        foreach (var (slug, url) in urls)
        {
            if (matches[url].Count() != 1)
                throw new CatalogueImportException($"Expected exactly one current playback match for '{slug}'.");
        }

        var films = metadata.Films.Where(entry => urls.ContainsKey(entry.Key)).ToArray();
        var categoryKeys = films.SelectMany(entry => entry.Value.Categories).ToHashSet(StringComparer.Ordinal);
        var categoryQuery = db.Categories.Include(category => category.Translations);
        var existing = await (apply ? categoryQuery : categoryQuery.AsNoTracking()).ToListAsync(cancellationToken);
        var categories = new Dictionary<string, Category>(StringComparer.Ordinal);
        var newCategories = 0;
        var newTranslations = 0;
        foreach (var (key, labels) in metadata.Categories.Where(entry => categoryKeys.Contains(entry.Key)))
        {
            var known = existing.Where(category => SameLabel(category.Name, labels.En) ||
                SameLabel(category.Name, labels.Pl) || category.Translations.Any(translation =>
                    (translation.LanguageCode == "en" && SameLabel(translation.Name, labels.En)) ||
                    (translation.LanguageCode == "pl" && SameLabel(translation.Name, labels.Pl)))).ToArray();
            if (known.Length > 1 || (known.Length == 1 && categories.ContainsValue(known[0])))
                throw new CatalogueImportException($"Ambiguous existing category for '{key}'.");

            var category = known.SingleOrDefault() ?? new Category(labels.En, null);
            categories.Add(key, category);
            if (known.Length == 0)
            {
                newCategories++;
                if (apply) db.Categories.Add(category);
            }
            foreach (var (language, name) in new[] { ("en", labels.En), ("pl", labels.Pl) })
            {
                if (category.Translations.Any(translation => translation.LanguageCode == language)) continue;
                newTranslations++;
                if (apply) category.Translations.Add(new CategoryTranslation(category.Id, language, name));
            }
        }

        var entries = new List<FilmChange>();
        foreach (var (slug, film) in films)
        {
            var video = matches[urls[slug]].Single();
            var director = string.IsNullOrWhiteSpace(video.Director) ? film.Director : null;
            var cast = string.IsNullOrWhiteSpace(video.Cast) ? film.Cast : null;
            int? duration = video.DurationMinutes is null or 0 ? film.DurationMinutes : null;
            var addedCategories = film.Categories.Where(key => !video.Categories.Any(category =>
                category.Id == categories[key].Id)).ToArray();
            entries.Add(new FilmChange(slug, video.Id, director, cast, duration, addedCategories));
            if (!apply) continue;
            if (director is not null) video.Director = director;
            if (cast is not null) video.Cast = cast;
            if (duration is not null) video.DurationMinutes = duration;
            foreach (var key in addedCategories) video.Categories.Add(categories[key]);
        }

        if (apply) await db.SaveChangesAsync(cancellationToken);
        return new Report(entries, newCategories, newTranslations);
    }

    private static bool SameLabel(string left, string right) =>
        string.Equals(left.Trim(), right.Trim(), StringComparison.OrdinalIgnoreCase);

    private sealed record EditorialData(Dictionary<string, CategoryLabels> Categories, Dictionary<string, Film> Films);
    private sealed record CategoryLabels(string En, string Pl);
    private sealed record Film(string Director, string? Cast, int DurationMinutes, string[] Categories, string[] Sources);

    public sealed record FilmChange(string Slug, int Id, string? Director, string? Cast, int? DurationMinutes, string[] Categories);
    public sealed record Report(IReadOnlyList<FilmChange> Films, int NewCategories, int NewTranslations);
}
