# Disclaimer

**Please read this before you install or use plsync.**

## You are responsible for how you use it

plsync is a general-purpose tool. It reads public playlist pages, searches the
Soulseek network through slskd (software you run yourself), and organises files
into your own music library. What you search for, download, keep and share is
decided by **you alone**.

- You are solely responsible for making sure that your use of plsync complies
  with the law where you live (including copyright law) and with the terms of
  service of every website and network it talks to (for example Spotify,
  Deezer, Soulseek, MusicBrainz and LRCLIB).
- Only download and share music you have the right to download and share:
  releases you bought, own on physical media, or that are freely licensed.
- plsync **does not endorse, encourage or support piracy** or any other
  infringement of copyright or related rights.

## No warranty, no liability

plsync is free software, provided **"as is", without warranty of any kind**,
express or implied, including (but not limited to) the warranties of
merchantability, fitness for a particular purpose and non-infringement. See
sections 15 and 16 of the [GNU General Public License](LICENSE).

To the fullest extent permitted by law, **the author and the contributors are
not liable** for any claim, damage, loss or other liability, whether in
contract, tort or otherwise, arising from, out of or in connection with the
software or its use or misuse. That includes, among others: legal claims by
third parties, lost or damaged files, account suspensions by any service, costs,
and data sent over networks you connect it to.

If you do not accept these terms, do not use plsync.

## No affiliation

plsync is an independent hobby project. It is not affiliated with, endorsed by
or sponsored by Spotify, Deezer, Soulseek, slskd, Navidrome, MusicBrainz,
LRCLIB, AcoustID, Last.fm, ListenBrainz or Bang & Olufsen. Their names and
trademarks belong to their owners and are used only to describe what plsync
works with.

## Privacy

plsync runs on your own server and sends no telemetry. It contacts only the
services you use with it (listed above) and the slskd you point it at. Files it
downloads keep only the song's own metadata. Keep `secrets/master.key` and
`.env` private: they unlock the logins you store.
