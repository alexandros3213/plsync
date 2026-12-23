// Shown inside the plugin's card on the Plugins page while it is on.
// ctx: id, call(path, {method, body}), audioUrl(songId), esc, icon, toast, fmtDur.
export default function mount(el, ctx) {
  const draw = (r) => {
    el.innerHTML = `<p style="margin:0 0 8px">${r.count} song${r.count === 1 ? "" : "s"} counted${r.last ? `; the last one: ${ctx.esc(r.last)}` : ""}.</p>
      <button type="button" data-reset>${ctx.icon("x")}Reset the counter</button>`;
  };
  ctx.call("status").then(draw).catch((err) => { el.textContent = err.message; });
  const onClick = async (e) => {
    if (!e.target.closest("[data-reset]")) return;
    draw({ ...(await ctx.call("reset", { method: "POST" })), last: null });
    ctx.toast("Counter reset");
  };
  el.addEventListener("click", onClick);
  return () => el.removeEventListener("click", onClick);  // when the page closes
}
