using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using NetFilmx_Storage.Context;
using NetFilmx_Storage.PostgreSql.Catalogue;

namespace NetFilmx_Web;

public static class CatalogueCommand
{
    public static async Task<int> RunAsync(string[] args)
    {
        if (args is not (["plan"] or ["import", "--confirm-empty-database", "--confirm-reviewed-media"]
            or ["metadata", "plan" or "apply"] or ["add", "--confirm-reviewed-media", _, ..]))
        {
            Console.Error.WriteLine("Usage: catalogue plan | catalogue import --confirm-empty-database --confirm-reviewed-media | catalogue metadata plan | catalogue metadata apply | catalogue add --confirm-reviewed-media <slug> ...");
            return 2;
        }

        var plan = CataloguePlan.Load();
        if (args[0] == "plan")
        {
            Console.WriteLine(JsonSerializer.Serialize(new
            {
                videos = plan.Videos.Length,
                series = plan.Series.Length,
                pendingPlayback = plan.Videos.Where(v => v.PlaybackObjectKey is null).Select(v => v.Slug),
                subtitleTracks = plan.Videos.Sum(v => v.Subtitles?.Length ?? 0),
                pendingSubtitles = plan.Videos.SelectMany(v => (v.Subtitles ?? []).Where(s => s.ObjectKey is null).Select(s => new { video = v.Slug, s.TrackKey, s.Language })),
                entries = plan.Videos.Select(v => new { v.Slug, v.SourceObjectKey, v.PlaybackObjectKey, v.Subtitles })
            }));
            return 0;
        }

        try
        {
            var connection = Environment.GetEnvironmentVariable("ConnectionStrings__DefaultConnection");
            if (string.IsNullOrWhiteSpace(connection))
                throw new CatalogueImportException("Set ConnectionStrings__DefaultConnection for the intended PostgreSQL database.");
            var origin = Environment.GetEnvironmentVariable("CloudflareR2__PublicUrl");
            if (string.IsNullOrWhiteSpace(origin))
                throw new CatalogueImportException("Set CloudflareR2__PublicUrl to the reviewed media HTTPS origin.");
            await using var db = new NetFilmxDbContext(new DbContextOptionsBuilder<NetFilmxDbContext>()
                .UseNpgsql(connection, options => options.MigrationsAssembly(NetFilmxDatabaseOptions.PostgreSqlMigrationsAssembly))
                .Options);
            if (args[0] == "metadata")
            {
                var report = await CatalogueMetadata.UpdateAsync(db, plan, origin, apply: args[1] == "apply");
                Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions(JsonSerializerDefaults.Web)));
                return 0;
            }

            if (args[0] == "add")
            {
                var added = await CatalogueImporter.AddFilmsAsync(db, plan, origin, args[2..]);
                Console.WriteLine(JsonSerializer.Serialize(new { added }));
                return 0;
            }

            await CatalogueImporter.ImportAsync(db, plan, origin);
            Console.WriteLine($"Imported {plan.Videos.Length} videos and {plan.Series.Length} series.");
            return 0;
        }
        catch (CatalogueImportException error)
        {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
        catch (Exception)
        {
            Console.Error.WriteLine("Catalogue operation failed; verify database configuration and schema.");
            return 1;
        }
    }
}
