// The (?) buttons (vision4 item 3): press one and C-90 explains that part of
// the app. Works at every snark level, Off included: help is not snark. When
// the mascot can't talk (hidden, or no sprite), the text shows in a small
// bubble next to the (?).
import { esc } from "./core.js";

export const HELP = {
  // pages
  "page.overview": ["Home", "This page sums up your library: how many songs are downloaded, found in your own folder, not found or waiting. Next steps lists what needs you. The charts show downloads per day and per hour."],
  "page.welcome": ["Getting started", "Paste a public Spotify playlist link. plsync reads it, finds each song on Soulseek in the quality you choose, and gives Navidrome a playlist file. It keeps it in sync after that."],
  "page.plugins": ["Plugins", "A plugin adds a feature to plsync, like lyrics. Copy its folder into data/worker/plugins/ on the server, press Look for new plugins, and switch it on. Each card says what the plugin may touch: which websites it connects to and whether it may change music files. It never changes your own files. If a plugin keeps failing, plsync switches it off and says why."],
  "dc.releases": ["New releases", "Release Radar looks every Friday at the artists you play most in Navidrome (then the artists of your playlists) and lists their albums, EPs and singles from the last six weeks. Get the album makes it a playlist of its own that downloads like the others. Switch it off or change how many artists it checks in Settings → Discover."],
  "page.library": ["Library health", "A check-up of the music plsync manages: formats, hi-res vs CD, files that are probably made from MP3, songs without MusicBrainz IDs or covers, songs downloaded although you have them, and leftover files. Cleaning up moves files to a trash folder for a week first; your own files are never touched."],
  "page.wrapped": ["Wrapped", "Your year (or month) in plsync: what was downloaded, upgraded and found in your library, how many of Discover's songs you actually played, what your library is made of and your busiest days. Counted on your own server; play counts come from Navidrome."],
  "page.setup": ["Setup", "plsync needs your slskd (in a container of its own: see docs/slskd), a Soulseek account set in slskd, and ideally your Navidrome login. Each step shows whether its last check worked; Test checks it again now."],
  "page.playlists": ["Playlists", "Every playlist plsync mirrors. The bar shows how much is playable. Click a name to see its songs. Each playlist and each song has a ⋮ menu with more."],
  "page.queue": ["Queue", "Every song of the sync that is running: waiting, searching, downloading, done or failed, with the number of tries. When nothing runs, it shows what the next sync will try."],
  "page.discover": ["Discover", "Suggestions of new songs, built from the artists you play and the playlists you switch on. Nothing is downloaded until you pick a song or a Discovery playlist is made."],
  "page.review": ["Review", "One place for every song that needs a decision: a file to listen to, a song not found yet, a lower-quality copy, or a song you skipped."],
  "page.logs": ["Logs", "Every sync records what happened to each song and why. Pick a run on the left. Download saves a run, a playlist's history or the worker log."],
  "page.settings": ["Settings", "Everything you can change without restarting. Changes apply from the next sync. Paths, ports and addresses stay in the .env file."],
  // home
  "home.kpis": ["The numbers", "Tracks: songs in all playlists. In library: downloaded by plsync. Owned: songs you already had, used as they are. Not found: still missing. Waiting: not tried yet. Library files: what the folder scan saw."],
  "home.next": ["Next steps", "What needs you now, most urgent first. Each card opens the right page."],
  "home.activity": ["Added per day", "Songs added to your library each day for the last 30 days. Bright: downloaded. Dim: found in your own folder."],
  "home.heatmap": ["Downloads by hour", "When downloads finish, by weekday and hour (UTC), over 90 days. Brighter squares mean more downloads."],
  "home.status": ["Track status", "Every song by state. Removed songs left all your playlists."],
  "home.soulseek": ["You and the network", "Soulseek only works because people share. Downloaded: songs plsync got from other people. Shared back: songs others downloaded from you (plsync counts slskd's uploads every 10 minutes; slskd itself forgets them). Ratio: shared back ÷ downloaded. Keep slskd running and share your folder, and the number grows by itself."],
  "set.group.sharing": ["Sharing on Soulseek", "slskd can share plsync's share folder instead of your whole music folder. plsync fills it with hard links (no extra space) to every file in the music folder except the ones you hide: playlists switched off below, and Discover playlists if you say so. Your real files never move, and Navidrome never sees the folder."],
  "set.apps": ["App tokens", "The phone and desktop players use plsync for Keep, Wrong song and your Soulseek stats. Give each device its own token: it can do only what the apps need, and you can revoke it here without changing your main password."],
  "review.wrong": ["Maybe wrong", "After each download plsync compares the file with the song: its length and how well the file name matches. If something looks off, the song waits here. Listen: if it's right, say so; if not, search for another file or put another song in its place."],
  // playlists
  "pl.add": ["Adding a playlist", "Paste the link from Spotify (Share → Copy link to playlist). It must be public. plsync reads it right away and downloads what's missing."],
  "pl.tracks": ["Songs of a playlist", "Filter by state with the chips, search with the box (/ jumps there), switch rows and grid. The ⋮ on each song: play a preview, find another version, use your own file, leave it out, or delete it."],
  "pl.extra": ["Songs not on Spotify", "Add a song Spotify doesn't have (a rare release, your own recording). Upload a file or pick one from your music folder. It stays in this playlist and goes into the playlist file for Navidrome."],
  "pl.search": ["Search", "Searches titles, artists and albums, ignoring accents and case. Choose All playlists to look everywhere."],
  // queue
  "queue.states": ["Queue states", "Waiting: not tried yet. Searching: asking Soulseek. Downloading: a file is coming. Done or lower quality: it's in your library. Failed: tried again later. Held: a near match waits for you under Review."],
  // discover
  "dc.auto": ["Automatic playlists", "When on, a Discovery playlist is made every few days from your best suggestions and the songs you picked. It syncs like any playlist, into Discovery/<name>/."],
  "dc.learns": ["What Discover learns from", "Your play counts and stars in Navidrome, ListenBrainz and Last.fm if connected, and the artists in playlists switched on for Discover. The mix slider in Settings sets the balance."],
  "dc.weekly": ["Discover Weekly", "Your own Spotify Discover Weekly, mirrored every week. Keep each week saves last week as its own playlist. Replace deletes last week's files unless you starred them or another playlist has them."],
  "dc.suggestions": ["Suggestions", "Songs you don't have yet, with the reason they were suggested. Pick: goes into the next Discovery playlist. Get now: downloads it right away. Not for me: never shown again."],
  "dc.batches": ["Discovery playlists", "Playlists Discover has made so far. They live under Discovery/ in your music folder."],
  // review
  "review.decide": ["Listen & decide", "A file was found but its length differs a little from Spotify's, or you already had the song. Listen, then keep it or ask for another."],
  "review.missing": ["Not found", "No good file yet. plsync keeps trying on its own. You can upload your own file, pick one from your library, or try other names: the song may be shared under a different spelling."],
  "review.lower": ["Lower quality", "No file was found at the quality you asked for, so a lower one plays for now. plsync keeps looking and replaces it by itself."],
  "review.skipped": ["Skipped", "Songs you told plsync to stop looking for. Search again brings one back."],
  // logs
  "logs.runs": ["Runs", "Each sync is a run: scheduled ones on the timer, manual ones when you pressed Sync, and small manual runs for actions like uploads."],
  "logs.download": ["Download logs", "Save the selected run, the playlist's history or the raw worker log as text, Markdown, CSV or JSON. Logins are never in it."],
  // settings
  "set.profiles": ["Profiles & backup", "Save all your settings under a name and switch with one click. Export saves them (and your playlists) to a file; Load reads one back after showing what would change. Logins are never in the file."],
  "set.group.library": ["Library", "Whether plsync looks for songs you already have, how strict that check is, and how downloaded files are arranged in folders."],
  "set.group.matching": ["Quality & matching", "Which Soulseek files are good enough: formats, the format order, bit depth, sample rate, how close the length and names must be."],
  "set.group.quality": ["Not found & lower quality", "What happens when a song can't be found: spelling variants, a lower-quality last resort, and how often plsync looks for a better copy."],
  "set.group.sync": ["Sync", "How often plsync syncs, how many tries a song gets, the safety stop for big removals, the free-space minimum and nightly backups."],
  "set.group.sources": ["Metadata", "Where album, track number, year and covers come from. MusicBrainz is open and needs no account; Spotify's public pages fill the gaps. The Spotify API is never used."],
  "set.group.recommendations": ["Discover settings", "How suggestions are made: how often, how many songs, what they learn from and which service finds similar artists."],
  "set.group.navidrome": ["Navidrome", "Smart playlists are rule files Navidrome fills itself (for example songs from Discover you never played). The star and rating rules let you steer Discover from any Navidrome app: love a suggestion and it is kept for good; rate it 1★ and it goes."],
  "set.group.soulseek": ["Soulseek (advanced)", "Timeouts for searches and downloads, and how many files to try per song. The defaults work for most people."],
  "set.group.notifications": ["Notifications", "Get a message on your phone when something needs you. Pick the events here, then set up ntfy, Discord or Telegram below and press Send a test message."],
  "set.backups": ["Backups", "A copy of plsync's database every night. Your stored logins are encrypted with secrets/master.key, which is not in the backup: save that file somewhere else too."],
  "set.peers": ["Peers that failed before", "plsync remembers Soulseek users whose files stalled, were broken, were the wrong song or were made from MP3. Their files are tried after others; after 3 failures in a row a peer is skipped for a day. A success clears the streak."],
  "set.creds": ["Credentials", "Logins are stored encrypted and never shown again. The mark next to each one says whether it worked the last time plsync used it. Test tries it now."],
  "set.match.format_priority": ["How strict is the order", "Quality first: a better file always wins, and the format order only breaks ties. Strict: an earlier format in your order always wins, even over better audio."],
  "set.sync.max_removal_fraction": ["Safety stop", "If one read would remove more than this share of a playlist, nothing changes: a broken read looks exactly like that. Weekly playlists skip this check."],
  "set.recommendations.blend": ["Playlists or what you play", "0 starts Discover only from your playlists, 1 only from what you play in Navidrome, ListenBrainz or Last.fm. 0.5 weighs both equally."],
  "set.sync.weekly_keep": ["Weekly copies", "For Discover Weekly set to Keep each week: how many old weeks to keep. Older copies are removed, and their files too unless you starred them or another playlist has them."],
  "set.sync.min_free_gb": ["Free-space minimum", "Below this much free space, downloads pause and you get a notification, so the disk never fills up completely."],
  // chrome
  "theme.snark": ["Snark level", "Full edgy: tips and opinions about privacy, DRM and owning your music. Tips only: just tips. Off: I only talk when you press a ?."],
  "theme.install": ["Phone app", "Puts plsync on your phone's home screen as an app, without the browser bars. It needs the server's https:// address (Tailscale HTTPS). On iPhone: Safari → Share → Add to Home Screen. You sign in once and stay signed in for 90 days."],
  "theme.voice": ["Voice", "The little tape sounds I make while I talk. They have their own switch and volume, separate from the UI sounds."],
  "theme.motion": ["Motion", "Full: every animation. Standard: the quieter set. Off: nothing moves. Your system's reduce-motion setting means Off."],
};

export function helpTip(id, label = "") {
  const entry = HELP[id];
  if (!entry) return "";
  return `<button type="button" class="help-q" data-help="${esc(id)}" aria-label="What is ${esc(label || entry[0])}?">?</button>`;
}

let pop = null;
export function showHelp(id, anchor) {
  const entry = HELP[id];
  if (!entry) return;
  const [title, text] = entry;
  if (window.plsyncMascot?.explain?.(title, text)) return;
  // fallback: a small bubble next to the (?)
  pop?.remove();
  pop = document.createElement("div");
  pop.className = "help-pop card chrome";
  pop.setAttribute("role", "dialog");
  pop.innerHTML = `<b>${esc(title)}</b><p>${esc(text)}</p><button type="button" class="m-close" aria-label="Close">×</button>`;
  document.body.append(pop);
  const r = anchor.getBoundingClientRect();
  const w = Math.min(300, innerWidth - 16);
  pop.style.width = `${w}px`;
  pop.style.left = `${Math.max(8, Math.min(r.left, innerWidth - w - 8))}px`;
  pop.style.top = `${Math.min(r.bottom + 8, innerHeight - pop.offsetHeight - 8)}px`;
  const close = () => { pop?.remove(); pop = null; removeEventListener("pointerdown", outside, true); };
  const outside = (e) => { if (pop && !pop.contains(e.target)) close(); };
  pop.querySelector(".m-close").onclick = close;
  setTimeout(() => addEventListener("pointerdown", outside, true));
}
