// On every page while the plugin is on: a small badge with the count.
// host: id, name, settings, layer, asset(path), on(event, fn), c90.say(text),
// call(path), motion(), esc, toast. See GUIDE.md, "A plugin on every page".
export default async function start(host) {
  if (!host.settings.show_badge) return undefined;
  const badge = document.createElement("button");
  badge.type = "button";
  badge.style.cssText = "position:fixed;right:16px;top:72px;padding:4px 10px;border-radius:999px;"
    + "border:1px solid var(--border);background:var(--card);color:var(--foreground);font:inherit;font-size:11px;cursor:pointer";
  badge.title = "My plugin: songs counted";
  host.layer.append(badge);

  const refresh = async () => {
    const r = await host.call("status");
    badge.textContent = `♪ ${r.count}`;
  };
  await refresh();
  const off = host.on("song", () => setTimeout(refresh, 1500));  // a download just arrived
  badge.addEventListener("click", () => host.c90.say(host.settings.greeting || "Hi!"));

  return () => { off(); badge.remove(); };  // switched off: clean up
}
