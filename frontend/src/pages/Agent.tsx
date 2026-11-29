import { AlertTriangle, Bot, Check, CheckCircle2, ExternalLink, Loader2, Mail, Music, RotateCw, Send, Trash2, Upload, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Label, Select } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { api, ApiError, clipFileUrl } from "@/lib/api";
import { cn } from "@/lib/utils";

interface Check { key: string; ok: boolean; text: string; fix: string }
interface AgentClip {
  id: number; clip_id: number; state: string; attempt: number; title: string; reason: string; score: number;
  hook: string; file: string | null; render: { state?: string; stage?: string; error?: string };
  duration?: number; music?: string | null; lufs?: number | null; fx: number; checks: Check[]; note: string;
  options: Record<string, unknown>; history: { note: string; summary: string[] }[];
}
interface Run {
  id: number; url: string; job_id: string; state: string; style: string; title: string; error?: string | null;
  notified?: number | null; created: number; settings: { profile: string; count: number; min_len: number; max_len: number };
  job: { state?: string; stage?: string; progress?: number }; clips: AgentClip[];
}
interface Options {
  profiles: { key: string; label: string }[]; default_profile: string;
  styles: { key: string; label: string }[]; default_style: string;
  moods: Record<string, number>; mood_names: string[]; email: { configured: boolean; to: string };
}
interface MusicInfo { tracks: { name: string; mood: string }[]; moods: Record<string, number>; mood_names: string[]; sources: { label: string; mood: string; url: string }[] }

const RUN_LABEL: Record<string, string> = { analyzing: "Finding moments", rendering: "Editing", review: "Ready to review", done: "Done", failed: "Failed" };
const CLIP_LABEL: Record<string, string> = { queued: "Waiting", rendering: "Rendering", review: "Ready", flagged: "Needs a look", approved: "Approved", rejected: "Rejected" };
const CLIP_TONE: Record<string, string> = {
  queued: "bg-secondary text-muted-foreground", rendering: "bg-primary/10 text-primary", review: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400",
  flagged: "bg-amber-500/15 text-amber-700 dark:text-amber-400", approved: "bg-emerald-600 text-white", rejected: "bg-secondary text-muted-foreground line-through",
};
const QUICK = ["less zoom", "more hype", "no music", "different song", "no sound effects", "bigger captions", "cut the first 2 seconds", "end 2 seconds earlier"];

function NewRun({ opts, onStarted }: { opts: Options; onStarted: () => void }) {
  const [url, setUrl] = useState("");
  const [profile, setProfile] = useState(opts.default_profile);
  const [count, setCount] = useState(3);
  const [lo, setLo] = useState(15);
  const [hi, setHi] = useState(40);
  const [style, setStyle] = useState(opts.default_style);
  const [rights, setRights] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const go = async () => {
    setBusy(true);
    setErr("");
    try {
      await api("/api/agent/runs", { json: { url, profile, count, min_len: lo, max_len: hi, style, rights } });
      setUrl("");
      onStarted();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "That didn't work.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="surface space-y-4 rounded-xl p-5">
      <h2 className="flex items-center gap-2 text-lg font-semibold"><Bot className="size-5 text-primary" /> New run</h2>
      <div>
        <Label htmlFor="agent-url">Video link</Label>
        <Input id="agent-url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://www.youtube.com/watch?v=… (or a file path on this PC)" />
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <div className="lg:col-span-2">
          <Label htmlFor="agent-profile">Content</Label>
          <Select id="agent-profile" value={profile} onChange={(e) => setProfile(e.target.value)}>
            {opts.profiles.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
          </Select>
        </div>
        <div>
          <Label htmlFor="agent-count">Best clips (up to)</Label>
          <Input id="agent-count" type="number" min={1} max={8} value={count} onChange={(e) => setCount(Number(e.target.value))} />
        </div>
        <div>
          <Label htmlFor="agent-lo">Min seconds</Label>
          <Input id="agent-lo" type="number" min={5} max={120} value={lo} onChange={(e) => setLo(Number(e.target.value))} />
        </div>
        <div>
          <Label htmlFor="agent-hi">Max seconds</Label>
          <Input id="agent-hi" type="number" min={10} max={180} value={hi} onChange={(e) => setHi(Number(e.target.value))} />
        </div>
      </div>
      <div>
        <Label htmlFor="agent-style">Edit style</Label>
        <Select id="agent-style" value={style} onChange={(e) => setStyle(e.target.value)}>
          {opts.styles.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
        </Select>
      </div>
      <label className="flex items-start gap-3 text-[15px]">
        <input type="checkbox" checked={rights} onChange={(e) => setRights(e.target.checked)} className="mt-1 size-4 accent-[hsl(var(--primary))]" />
        <span>I own this video or have the creator's permission to clip and repost it.</span>
      </label>
      {err && <p role="alert" className="rounded-lg bg-red-500/10 px-4 py-3 text-red-600 dark:text-red-400">{err}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button size="lg" disabled={busy || !url.trim() || !rights} onClick={go}>
          {busy ? <Loader2 className="animate-spin" /> : <Bot />} Start the agent
        </Button>
        <p className="text-sm text-muted-foreground">It finds the best moments, edits them in your reference style, checks them, then e-mails you. Nothing is posted without your approval.</p>
      </div>
    </section>
  );
}

function EmailCard({ email }: { email: Options["email"] }) {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const test = async () => {
    setBusy(true);
    try {
      const r = await api<{ to: string }>("/api/agent/test-email", { method: "POST" });
      setMsg({ ok: true, text: `Test sent to ${r.to}.` });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "That didn't work." });
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="surface space-y-3 rounded-xl p-5">
      <h2 className="flex items-center gap-2 font-semibold"><Mail className="size-4 text-primary" /> Review alerts</h2>
      {email.configured ? (
        <p className="text-[15px]">E-mails go to <span className="font-medium">{email.to}</span>.</p>
      ) : (
        <p className="text-[15px] text-muted-foreground">
          Not set up yet. Add <code className="rounded bg-secondary px-1">RECAPLY_SMTP_USER</code> and a Gmail app password in{" "}
          <code className="rounded bg-secondary px-1">RECAPLY_SMTP_PASSWORD</code> to <code className="rounded bg-secondary px-1">.env</code>, then restart.{" "}
          <a className="text-primary hover:underline" href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener noreferrer">Create an app password</a>
        </p>
      )}
      <Button variant="secondary" size="sm" disabled={busy || !email.configured} onClick={test}>
        {busy ? <Loader2 className="animate-spin" /> : <Send />} Send a test
      </Button>
      {msg && <p role="status" className={cn("text-sm", msg.ok ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400")}>{msg.text}</p>}
    </section>
  );
}

function MusicCard() {
  const [info, setInfo] = useState<MusicInfo | null>(null);
  const [mood, setMood] = useState("hype");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const file = useRef<HTMLInputElement>(null);
  const load = useCallback(() => { api<MusicInfo>("/api/agent/music").then(setInfo).catch(() => setInfo(null)); }, []);
  useEffect(load, [load]);
  const upload = async (f: File) => {
    setBusy(true);
    setMsg("");
    const fd = new FormData();
    fd.append("file", f);
    fd.append("mood", mood);
    try {
      const csrf = document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content ?? "";
      const res = await fetch("/api/agent/music", { method: "POST", body: fd, headers: { "X-CSRF-Token": csrf }, credentials: "same-origin" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "Upload failed.");
      setMsg(`Added to ${mood}.`);
      load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setBusy(false);
      if (file.current) file.current.value = "";
    }
  };
  if (!info) return null;
  return (
    <section className="surface space-y-3 rounded-xl p-5">
      <h2 className="flex items-center gap-2 font-semibold"><Music className="size-4 text-primary" /> Music library</h2>
      <div className="flex flex-wrap gap-1.5">
        {info.mood_names.map((m) => (
          <span key={m} className={cn("rounded-full px-2.5 py-1 text-sm ring-1 ring-inset", info.moods[m] ? "bg-primary/10 ring-primary/30" : "ring-border text-muted-foreground")}>
            {m} · {info.moods[m] ?? 0}
          </span>
        ))}
      </div>
      {!info.tracks.length && <p className="text-sm text-amber-700 dark:text-amber-400">No music yet, so shorts are made without it. Add a few tracks per mood.</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Select value={mood} onChange={(e) => setMood(e.target.value)} aria-label="Mood" className="w-36">
          {info.mood_names.map((m) => <option key={m} value={m}>{m}</option>)}
        </Select>
        <input ref={file} type="file" accept="audio/*" className="hidden" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
        <Button variant="secondary" size="sm" disabled={busy} onClick={() => file.current?.click()}>
          {busy ? <Loader2 className="animate-spin" /> : <Upload />} Add a track
        </Button>
      </div>
      {msg && <p role="status" className="text-sm text-muted-foreground">{msg}</p>}
      <div>
        <p className="mb-1.5 text-sm text-muted-foreground">Free to use in social videos (download, then add here):</p>
        <ul className="grid gap-1 text-sm">
          {info.sources.map((s) => (
            <li key={s.url}>
              <a href={s.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">
                {s.label} <ExternalLink className="size-3.5" />
              </a>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-sm text-muted-foreground">Trending TikTok / Reels sounds can't be downloaded for reuse: they get muted or claimed. Add those in the app when you post, if you want them.</p>
      </div>
    </section>
  );
}

function ClipCard({ run, c, reload }: { run: Run; c: AgentClip; reload: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const working = c.state === "queued" || c.state === "rendering";
  const call = async (what: string, path: string, json: unknown, ok: (r: { summary?: string[] }) => string) => {
    setBusy(what);
    setMsg(null);
    try {
      const r = await api<{ summary?: string[] }>(path, { json });
      setMsg({ ok: true, text: ok(r) });
      setNote("");
      reload();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "That didn't work." });
    } finally {
      setBusy("");
    }
  };
  const revise = (text: string) => call("revise", `/api/agent/clips/${c.id}/revise`, { note: text }, (r) => `Re-editing: ${(r.summary ?? []).join(", ")}.`);
  const failed = c.checks.filter((k) => !k.ok);
  return (
    <article className="surface flex flex-col overflow-hidden rounded-xl">
      <div className="relative aspect-[9/16] max-h-[520px] w-full bg-black">
        {c.file && !working ? (
          <video key={c.file + c.attempt} src={clipFileUrl(run.job_id, c.file)} controls playsInline preload="metadata" className="size-full object-contain" />
        ) : (
          <div className="grid size-full place-items-center p-6 text-center text-[15px] text-white/80">
            <div className="space-y-3">
              <Loader2 className="mx-auto size-7 animate-spin" />
              <p>{c.render.stage || CLIP_LABEL[c.state] || c.state}</p>
            </div>
          </div>
        )}
        <span className={cn("absolute left-2 top-2 rounded-full px-2.5 py-1 text-xs font-semibold", CLIP_TONE[c.state])}>{CLIP_LABEL[c.state] ?? c.state}</span>
      </div>
      <div className="flex flex-1 flex-col gap-3 p-4">
        <div>
          <h3 className="font-semibold leading-snug">{c.title || `Clip ${c.clip_id}`}</h3>
          {c.reason && <p className="mt-1 text-[15px] text-muted-foreground">{c.reason}</p>}
        </div>
        <p className="flex flex-wrap gap-x-3 gap-y-1 text-sm text-muted-foreground">
          {c.duration != null && <span>{Math.round(c.duration)} s</span>}
          {c.lufs != null && <span>{c.lufs.toFixed(1)} LUFS</span>}
          <span>{c.fx} hits</span>
          <span className="truncate">{c.music ? `♪ ${c.music.split("/").pop()}` : "no music"}</span>
        </p>
        {failed.length > 0 && (
          <ul className="space-y-1 rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-800 dark:text-amber-300">
            {failed.map((k) => <li key={k.key} className="flex gap-1.5"><AlertTriangle className="mt-0.5 size-4 shrink-0" /> {k.text}</li>)}
          </ul>
        )}
        {c.history.length > 0 && (
          <ul className="space-y-1 text-sm text-muted-foreground">
            {c.history.map((h, i) => <li key={i}>“{h.note}” → {h.summary.join(", ") || "changed"}</li>)}
          </ul>
        )}
        {!working && c.state !== "approved" && c.state !== "rejected" && (
          <>
            <div className="flex flex-wrap gap-1.5">
              {QUICK.map((q) => (
                <button key={q} disabled={!!busy} onClick={() => revise(q)} className="rounded-full px-2.5 py-1 text-sm ring-1 ring-inset ring-border hover:bg-secondary disabled:opacity-50">{q}</button>
              ))}
            </div>
            <div className="flex gap-2">
              <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note, e.g. less zoom, louder music" aria-label="Revision note"
                onKeyDown={(e) => e.key === "Enter" && note.trim() && revise(note)} />
              <Button variant="secondary" disabled={!!busy || !note.trim()} onClick={() => revise(note)}>
                {busy === "revise" ? <Loader2 className="animate-spin" /> : <RotateCw />} Revise
              </Button>
            </div>
            <div className="mt-auto flex flex-wrap gap-2">
              <Button disabled={!!busy || !c.file} onClick={() => call("approve", `/api/agent/clips/${c.id}/approve`, {}, () => "Approved. Schedule it below.")}>
                <Check /> Approve
              </Button>
              <Button variant="ghost" className="text-destructive" disabled={!!busy} onClick={() => call("reject", `/api/agent/clips/${c.id}/reject`, { note }, () => "Rejected. The agent remembers your note.")}>
                <X /> Reject
              </Button>
            </div>
          </>
        )}
        {c.state === "approved" && c.file && (
          <Link to={`/social/compose?job=${encodeURIComponent(run.job_id)}&clip=${c.clip_id}&file=${encodeURIComponent(c.file)}`}
            className="mt-auto flex items-center justify-center gap-2 rounded-lg bg-primary px-3 py-2.5 text-[15px] font-medium text-primary-foreground hover:bg-primary/90">
            <Send className="size-4" /> Post or schedule
          </Link>
        )}
        {msg && <p role="status" className={cn("text-sm", msg.ok ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400")}>{msg.text}</p>}
      </div>
    </article>
  );
}

function RunView({ run, reload, focus }: { run: Run; reload: () => void; focus: boolean }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => { if (focus) ref.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }, [focus]);
  const active = run.state === "analyzing" || run.state === "rendering";
  const remove = async () => {
    if (!window.confirm("Remove this run from the list? The project and its files stay in Projects.")) return;
    await api(`/api/agent/runs/${run.id}`, { method: "DELETE" }).catch(() => undefined);
    reload();
  };
  return (
    <section ref={ref} className={cn("space-y-4", focus && "rounded-xl ring-2 ring-primary ring-offset-4 ring-offset-background")}>
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-lg font-semibold">{run.title}</h2>
          <p className="text-sm text-muted-foreground">
            {new Date(run.created * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })} · {run.settings.profile} · {run.settings.min_len}-{run.settings.max_len} s · best {run.settings.count}
            {run.notified ? " · e-mailed" : ""}
          </p>
        </div>
        <Badge>{RUN_LABEL[run.state] ?? run.state}</Badge>
        <Link to={`/p/${run.job_id}`} className="text-sm text-primary hover:underline">Open project</Link>
        <Button size="icon" variant="ghost" aria-label="Remove run" onClick={remove}><Trash2 /></Button>
      </div>
      {run.state === "analyzing" && (
        <div className="space-y-2">
          <p className="text-[15px] text-muted-foreground">{run.job.stage || "Waiting to start"}</p>
          <Progress value={Math.round((run.job.progress ?? 0) * 100)} indeterminate={!run.job.progress} />
        </div>
      )}
      {run.state === "failed" && <p className="rounded-lg bg-red-500/10 px-4 py-3 text-red-600 dark:text-red-400">{run.error || "The run failed."}</p>}
      {run.error && run.state !== "failed" && <p className="text-sm text-muted-foreground">{run.error}</p>}
      {run.clips.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {run.clips.map((c) => <ClipCard key={c.id} run={run} c={c} reload={reload} />)}
        </div>
      )}
      {active && run.clips.length === 0 && run.state !== "analyzing" && <p className="text-muted-foreground">Preparing the clips…</p>}
    </section>
  );
}

/** The clip agent: a link in, edited shorts in your reference style out, reviewed by you before anything is posted. */
export default function Agent() {
  const [params] = useSearchParams();
  const [opts, setOpts] = useState<Options | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [err, setErr] = useState("");
  const load = useCallback(async () => {
    try {
      const r = await api<{ runs: Run[] }>("/api/agent/runs");
      setRuns(r.runs);
      setErr("");
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Couldn't reach Clipforge.");
    }
  }, []);
  useEffect(() => {
    api<Options>("/api/agent/options").then(setOpts).catch(() => setErr("Couldn't load the agent's settings."));
    void load();
    const t = window.setInterval(load, 4000);
    return () => window.clearInterval(t);
  }, [load]);
  const focus = Number(params.get("run") || 0);
  const waiting = runs.reduce((n, r) => n + r.clips.filter((c) => c.state === "review" || c.state === "flagged").length, 0);
  return (
    <AppShell crumbs={[{ label: "Clip Agent" }]} wide>
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex-1">
          <h1 className="text-2xl font-bold tracking-tight">Clip Agent</h1>
          <p className="mt-1 text-[15px] text-muted-foreground">Paste a link. The agent picks the best moments, edits them like your reference reels and waits for your review.</p>
        </div>
        {waiting > 0 && <p className="flex items-center gap-1.5 text-[15px] font-medium text-emerald-600 dark:text-emerald-400"><CheckCircle2 className="size-4" /> {waiting} to review</p>}
      </div>
      {err && <p className="mt-4 rounded-lg bg-red-500/10 px-4 py-3 text-red-600 dark:text-red-400">{err}</p>}
      <div className="mt-5 grid gap-5 xl:grid-cols-[1fr_340px]">
        <div className="min-w-0 space-y-8">
          {opts && <NewRun opts={opts} onStarted={load} />}
          {runs.map((r) => <RunView key={r.id} run={r} reload={load} focus={r.id === focus} />)}
          {!runs.length && <p className="text-muted-foreground">No runs yet. Paste a GTA 6 stream or video above to start.</p>}
        </div>
        <aside className="space-y-5">
          {opts && <EmailCard email={opts.email} />}
          <MusicCard />
        </aside>
      </div>
    </AppShell>
  );
}
