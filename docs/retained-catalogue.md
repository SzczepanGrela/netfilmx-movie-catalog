# Preparing the retained-media catalogue

The embedded plan covers nine films and episodes, including the Caminandes
series. The seven October entries use their original retained media keys.
Spring and Coffee Run use the sources and adaptive HLS bundles documented below.
The old SQLite catalogue, the local demo SQL and the generated media manifest
are separate sources; neither the demo SQL nor the old generated seeder is an
authoritative map of retained media.

The new source is
[`retained-media.json`](../NetFilmx_Storage.PostgreSql/Catalogue/retained-media.json),
embedded in the PostgreSQL assembly. It contains metadata, not media bytes or
credentials. It deliberately omits unverified quality/HDR badges, incomplete
bundles and duplicate episodes. Initial credit prices are catalogue metadata
and can be reviewed before release.

## Inspect without a database or provider credentials

Operator decision, October 2, 2026: start the new release with new accounts and
empty user history. Preserve the old SQLite database as an archive, without
importing its YouTube rows, accounts, comments or purchases. Reuse the retained
R2 media and reviewed catalogue metadata. This decision does not authorize
deleting the old database, existing objects or either legacy container. Confirm
production rights, licence notices and credits for each title before publication.

```bash
dotnet run --project NetFilmx_Web --no-launch-profile -- catalogue plan
```

For a published application, use `dotnet NetFilmx_Web.dll catalogue plan`.
This administrative path exits before starting HTTP, Hangfire or startup
migrations. Schema 2 reports the planned HLS and subtitle references, including
any pending keys. These are the seven October source keys:

| Film/episode | Retained source key | Playback candidate |
| --- | --- | --- |
| Sintel | videos/sintel.mkv | Versioned HLS master + ten VTTs |
| Tears of Steel | videos/tears-of-steel.mp4 | Versioned HLS master |
| Charge | videos/charge.webm | Versioned HLS master |
| Elephants Dream | videos/elephants-dream.mp4 | Versioned HLS master |
| Caminandes: Llama Drama | videos/caminandes-llama-drama.ogv | Versioned HLS master |
| Caminandes: Gran Dillama | videos/caminandes-gran-dillama.mp4 | Versioned HLS master |
| Caminandes: Llamigos | videos/caminandes-llamigos.webm | Versioned HLS master |

After accepted publication/readback and NHP17-1, the operator authorized the
exact seventeen-reference patch on October 18. The October release used the approved seven-film HLS proposal. The existing
films retain those playback keys in the expanded manifest.

The [media review](media-review.md) records provenance; the
[subtitle contract](subtitles.md) preserves all ten original languages.
Publication and target HTTPS/CORS have accepted evidence; final-image
qualification uses the real manifest and public media, as described in the
[local procedure](final-catalogue-qualification.md). Application deployment remains separate.
The original/old MP4s and their publication packet are history, not a fallback
plan to apply alongside the HLS proposal. Never partially activate the catalogue.
No conversion, provider request or upload runs from the catalogue command.
Nullable playback and subtitle keys remain a validation guard: an incomplete
future plan cannot create a partially available catalogue or substitute a demo stream.

## Import only into a prepared, separate, empty PostgreSQL database

First complete the data/recovery and application release gates in
[the database guide](database-baseline.md). Keep the web application and
workers stopped against the new database during bootstrap. Apply the reviewed
PostgreSQL migrations through the [explicit release operation](release-database.md). The import command
does not create a database, apply migrations or upgrade a SQLite file.

Supply the separate target database through the runtime environment variable
`ConnectionStrings__DefaultConnection`. Supply the reviewed public media HTTPS
origin through `CloudflareR2__PublicUrl`. Do not put credentials in command
arguments, Git or this document. No R2 API key is required by the importer.

After the manifest and media have been reviewed:

```bash
dotnet NetFilmx_Web.dll catalogue import \
  --confirm-empty-database --confirm-reviewed-media
```

The command refuses pending playback/subtitle entries, pending database migrations and
an existing catalogue or account. It takes PostgreSQL table locks with a bounded
wait, checks emptiness and commits all catalogue rows, series and subtitle links in one
transaction. It uses generated IDs without resetting sequences. Running it
again refuses to replace or duplicate the imported catalogue. It does not
create accounts, import user history, schedule jobs, delete rows or mutate
object storage. Preserve the old database independently; this command is not
a backup, recovery tool or migration of existing account balances.

## Media lifetime and upload keys

Catalogue deletion removes the database entry and search entry; it retains the
video, poster and backdrop. URLs may refer to retained objects or be shared by
several entries, so neither a URL nor a database ID is proof of exclusive
ownership. The application's storage interface has no object-delete operation.
Physical deletion requires a separate reviewed inventory of references and
recovery copies. Do not apply an expiry lifecycle to the media bucket as if it
were a temporary-upload or backup bucket.

New uploads allocate fresh random keys, independent of the catalogue IDs:

- Posters: `uploads/posters/<uuid>.jpg|.png|.webp`.
- HLS: `uploads/videos/<uuid>/hls/master.m3u8` and its sibling playlists/segments
  and `subtitle-<source-stream-index>.vtt` sidecars.

Each upload attempt uses a new namespace, including retries for the same film.
The storage service returns a URL from the configured HTTPS media origin only
after the upload succeeds. Missing configuration fails the upload; it does not
fabricate a URL or publish an ephemeral local HLS fallback. Input filenames do
not determine object keys or staging filenames. Poster MIME types are restricted
to JPEG/PNG/WebP; this is not a substitute for validating and decoding their
contents, which remains part of the upload-security gate.

Failed uploads or a later failed database commit can leave unreferenced objects.
They are retained, not automatically deleted. Processing failures retain the
source for retry. See [durable upload processing](upload-processing.md) for the
private staging directory, persistent dispatch intent, queue and cancellation
behavior. Production mount/restart/resource acceptance and an explicit
orphan-retention policy remain release gates. These changes are not an asset
registry or proof of browser playback.

## Editorial film metadata

The embedded `retained-film-metadata.json` holds verified credits, whole-minute
running times and English and Polish category names. Running times use the
original-file probes from the retained HLS qualification. For an existing
PostgreSQL catalogue, run `catalogue metadata plan` with the intended database
connection and media origin before using `catalogue metadata apply` from the
same build. The plan is read-only. Both commands match films by the exact
playback address in the media manifest and reject missing or duplicate matches.
The write fills missing fields and links in one transaction. Restart the web
app after applying to rebuild its in-memory search index. The empty-database
import uses the same editorial data.

## Spring and Coffee Run

| Film | Reviewed source | Source SHA-256 |
| --- | --- | --- |
| Spring (2019), 7:44 | [Blender Studio licence](https://studio.blender.org/projects/spring/pages/about/) · [Full WebM with original soundtrack](https://commons.wikimedia.org/wiki/File:Spring_-_Blender_Open_Movie.webm) | `d691a199035cc7d295210b286f8f6734893c7d4358d228081af6f0da98a56343` |
| Coffee Run (2020), 3:05 | [Blender Studio licence](https://studio.blender.org/projects/coffee-run/pages/licensing/) · [Full WebM with original soundtrack](https://commons.wikimedia.org/wiki/File:Coffee_Run_-_Blender_Open_Movie-full_movie.webm) | `cd58fc73847d22e64fe7c1a3e5fb9de0c427282b11a79f83d121d8acbd9390c4` |

Both downloaded files end with a Creative Commons Attribution 4.0 notice.
The HLS encodes retain the complete films and closing credits. Each film
has a 480×720 poster cropped from a reviewed frame and a wider frame as its
backdrop. The attribution page links the downloadable originals, creators,
licences and changes. The extracted artwork uses frames from the story scenes.
The existing gateway delivers media without DRM. [CC BY 4.0 terms](https://creativecommons.org/licenses/by/4.0/legalcode.en)

The local inventory covers 341 files and 445,235,811 bytes, including both
WebMs, three HLS variant playlists per film, segments and four images. Its
SHA-256 is `22ca22697a1dfd9bdd58f1f08907085fd820760899d7139f9b1c8d1df85e458a`. The
HLS verifier checked checksums, references, segment alignment, stream formats
and source duration through the credits. Before adding catalogue rows, upload
these immutable keys to `netfilmx-assets`, verify them against the inventory,
and deploy the Worker allowlist with the existing bindings. The original
seven-film compiler and publication record document the October snapshot.

After the Worker serves the new artwork and media through its usual routes,
run the updated web image against the existing database and add both films
in a single transaction using the standard database and media-origin settings.

```bash
dotnet NetFilmx_Web.dll catalogue add --confirm-reviewed-media spring coffee-run
```

The add command uses the embedded standalone film definitions, assigns new
IDs and reuses matching categories. It rejects conflicting media identities
and repeating it creates zero rows. Restart the web app to refresh its search
index, then check catalogue navigation, per-film credits and playback.

## Candidates for a future release

- **Big Buck Bunny (2008)**. Original movie release, CC BY 3.0.
  [Licence and attribution](https://peach.blender.org/about/) · [Original release](https://peach.blender.org/download/)
- **Sol Levante (2020)**. Netflix Open Content assets, CC BY 4.0. Check the
  exact picture and soundtrack sources and the HDR-to-SDR conversion before
  choosing this edition. [Netflix Open Content](https://opencontent.netflix.com/)
- **Morevna episodes 3 and 4**. CC BY-SA 4.0. Check music, sound effects and
  the specific language version. If publishing adapted material, meet the
  ShareAlike requirements. [Episode 3](https://morevnaproject.org/anime/episode-3/)
  · [Episode 4](https://morevnaproject.org/anime/episode-4/)

Before publishing, record the exact upstream copy and its checksum, the rights
for video, audio, subtitles and artwork, and all required attribution and
change notices. Preserve the film credits and provide the source and licence
links on the watch page. Check the R2 and Workers usage budget after measuring
the encoded package. [Creative Commons BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode.en)
· [Creative Commons BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode.en)
