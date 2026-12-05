import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  Copy,
  Download,
  HeartPulse,
  Loader2,
  Pencil,
  Plus,
  Puzzle,
  RefreshCw,
  RotateCcw,
  Trash2,
  Wifi,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Switch,
  Textarea,
} from "../components/ui";
import { QuotaBars, type QuotaInfo } from "../components/QuotaBars";
import { useToast } from "../components/Toast";
import { apiFetch, formatTimeAgo } from "../lib/api";
import type { ProxyItem } from "./ProxiesPage";

export type ModelCapability = "chat" | "image" | "video" | "speech";

const MODEL_OPTIONS: { value: ModelCapability; label: string }[] = [
  { value: "chat", label: "Chat" },
  { value: "image", label: "Image" },
  { value: "video", label: "Video" },
  { value: "speech", label: "Speech" },
];

const ALL_MODELS: ModelCapability[] = ["chat", "image", "video", "speech"];

const MODEL_LABEL_MAP: Record<ModelCapability, string> = {
  chat: "Chat",
  image: "Image",
  video: "Video",
  speech: "Speech",
};

function toggleModelSelection(
  current: ModelCapability[],
  target: ModelCapability,
): ModelCapability[] {
  const nextSet = new Set(current);
  if (nextSet.has(target)) nextSet.delete(target);
  else nextSet.add(target);
  return ALL_MODELS.filter((m) => nextSet.has(m));
}

function SupportedModelsPicker({
  selected,
  onChange,
}: {
  selected: ModelCapability[];
  onChange: (next: ModelCapability[]) => void;
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between">
        <label className="text-xs font-medium text-zinc-300">Supported Models</label>
        <span className="text-[11px] text-zinc-500">
          {selected.length}/{ALL_MODELS.length} enabled
        </span>
      </div>
      <div className="grid grid-cols-4 gap-2">
        {MODEL_OPTIONS.map((opt) => {
          const active = selected.includes(opt.value);
          return (
            <button
              key={opt.value}
              type="button"
              aria-pressed={active}
              onClick={() => onChange(toggleModelSelection(selected, opt.value))}
              className={`inline-flex h-8 items-center justify-center gap-1.5 rounded-md border px-2 text-xs font-medium transition-colors cursor-pointer ${
                active
                  ? "border-blue-500/50 bg-blue-500/15 text-blue-300 hover:bg-blue-500/25"
                  : "border-zinc-800 bg-zinc-950/70 text-zinc-500 hover:border-zinc-700 hover:text-zinc-300"
              }`}
            >
              {active && <Check className="h-3 w-3 shrink-0" />}
              <span>{opt.label}</span>
            </button>
          );
        })}
      </div>
      {selected.length === 0 && (
        <p className="text-[11px] text-rose-400">Select at least one supported model.</p>
      )}
    </div>
  );
}

export interface AccountItem {
  id: string;
  label: string;
  cookie_count: number;
  proxy_id?: string | null;
  proxy_masked: string;
  proxy_ip?: string;
  proxy_status?: string;
  has_proxy: boolean;
  enabled: boolean;
  supported_models?: ModelCapability[];
  auto_reset?: boolean;
  last_reset_at?: number;
  last_reset_status?: string;
  last_reset_error?: string;
  requests_since_reset?: number;
  status: string;
  wss_connected: boolean;
  quota: QuotaInfo;
  last_used_at: number;
  last_keepalive_at: number;
  last_error: string;
}

export function AccountsPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const [modalOpen, setModalOpen] = useState(false);
  const [label, setLabel] = useState("");
  const [cookiesRaw, setCookiesRaw] = useState("");
  const [proxyId, setProxyId] = useState("");
  const [supportedModels, setSupportedModels] = useState<ModelCapability[]>(ALL_MODELS);
  const [autoReset, setAutoReset] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [downloadingExt, setDownloadingExt] = useState(false);

  const [editingAcc, setEditingAcc] = useState<AccountItem | null>(null);
  const [editLabel, setEditLabel] = useState("");
  const [editCookies, setEditCookies] = useState("");
  const [editProxyId, setEditProxyId] = useState("");
  const [editEnabled, setEditEnabled] = useState(true);
  const [editSupportedModels, setEditSupportedModels] = useState<ModelCapability[]>(ALL_MODELS);
  const [editAutoReset, setEditAutoReset] = useState(false);

  const [resetTarget, setResetTarget] = useState<AccountItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AccountItem | null>(null);
  const [refreshId, setRefreshId] = useState<string | null>(null);
  const [copyId, setCopyId] = useState<string | null>(null);
  const [delId, setDelId] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch<{ accounts: AccountItem[] }>("/admin/accounts"),
    refetchInterval: 5000,
  });

  const { data: proxiesData } = useQuery({
    queryKey: ["proxies"],
    queryFn: () => apiFetch<{ proxies: ProxyItem[] }>("/admin/proxies"),
  });

  const createMut = useMutation({
    mutationFn: () =>
      apiFetch("/admin/accounts", {
        method: "POST",
        body: JSON.stringify({
          label,
          cookies_raw: cookiesRaw,
          proxy_id: proxyId || null,
          enabled: true,
          supported_models: supportedModels,
          auto_reset: autoReset,
        }),
      }),
    onSuccess: () => {
      setModalOpen(false);
      setLabel("");
      setCookiesRaw("");
      setProxyId("");
      setSupportedModels(ALL_MODELS);
      setAutoReset(false);
      toast.success("Account imported and WSS tested.");
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["proxies"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (err: Error) => toast.error(`Import failed: ${err.message}`),
  });

  const toggleMut = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      apiFetch(`/admin/accounts/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled }),
      }),
    onSuccess: (_, vars) => {
      toast.info(vars.enabled ? "Account enabled." : "Account disabled.");
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });

  const openEditModal = (acc: AccountItem) => {
    setEditingAcc(acc);
    setEditLabel(acc.label);
    setEditCookies("");
    setEditProxyId(acc.proxy_id || "");
    setEditEnabled(acc.enabled);
    setEditSupportedModels(
      acc.supported_models && acc.supported_models.length > 0 ? acc.supported_models : ALL_MODELS,
    );
    setEditAutoReset(Boolean(acc.auto_reset));
  };

  const editMut = useMutation({
    mutationFn: () => {
      if (!editingAcc) throw new Error("No account selected");
      const payload: Record<string, unknown> = {
        label: editLabel,
        proxy_id: editProxyId || null,
        enabled: editEnabled,
        supported_models: editSupportedModels,
        auto_reset: editAutoReset,
      };
      if (editCookies.trim()) {
        payload.cookies_raw = editCookies.trim();
      }
      return apiFetch(`/admin/accounts/${editingAcc.id}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
    },
    onSuccess: () => {
      setEditingAcc(null);
      setEditCookies("");
      toast.success("Account updated.");
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["proxies"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (err: Error) => toast.error(`Update failed: ${err.message}`),
  });

  const resetMuseMut = useMutation({
    mutationFn: (id: string) =>
      apiFetch<{ ok: boolean; status: string }>(`/admin/accounts/${id}/reset`, {
        method: "POST",
      }),
    onSuccess: () => {
      const targetLabel = resetTarget?.label || "account";
      setResetTarget(null);
      setEditingAcc(null);
      toast.info(`Reset Muse started for ${targetLabel}.`);
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (err: Error) => toast.error(`Reset failed: ${err.message}`),
  });

  const refreshOneMut = useMutation({
    mutationFn: (id: string) => {
      setRefreshId(id);
      return apiFetch<{ ok: boolean; error?: string; account?: AccountItem }>(
        `/admin/accounts/${id}/refresh`,
        {
          method: "POST",
        },
      );
    },
    onSuccess: (res) => {
      if (res.ok) toast.success("Refreshed status, WSS tunnel & quota.");
      else toast.error(`Refresh completed with issue: ${res.error || "Unknown"}`);
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (err: Error) => toast.error(`Refresh failed: ${err.message}`),
    onSettled: () => setRefreshId(null),
  });

  const refreshAllMut = useMutation({
    mutationFn: () =>
      apiFetch<{ results: { ok: boolean; error?: string }[] }>("/admin/accounts/refresh", {
        method: "POST",
      }),
    onSuccess: (res) => {
      const results = res.results || [];
      const total = results.length;
      const okCount = results.filter((r) => r.ok).length;
      const firstErr = results.find((r) => !r.ok && r.error)?.error;
      if (total > 0 && okCount === 0) {
        toast.error(
          `Failed to refresh accounts (0/${total})${firstErr ? `: ${firstErr}` : ""}`,
        );
      } else if (okCount < total) {
        toast.error(
          `Refreshed ${okCount}/${total} enabled accounts${firstErr ? ` (${firstErr})` : ""}.`,
        );
      } else {
        toast.success(
          `Refreshed ${okCount}/${total} enabled accounts (status, WSS & quota).`,
        );
      }
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (err: Error) => toast.error(`Refresh all failed: ${err.message}`),
  });

  const keepaliveAllMut = useMutation({
    mutationFn: () => apiFetch("/admin/accounts/keepalive", { method: "POST" }),
    onSuccess: () => {
      toast.success("Keep-Alive All completed.");
      qc.invalidateQueries({ queryKey: ["accounts"] });
    },
    onError: (err: Error) => toast.error(`Keep-Alive All failed: ${err.message}`),
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => {
      setDelId(id);
      return apiFetch(`/admin/accounts/${id}`, { method: "DELETE" });
    },
    onSuccess: () => {
      setDeleteTarget(null);
      toast.info("Account deleted.");
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["proxies"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (err: Error) => toast.error(`Delete failed: ${err.message}`),
    onSettled: () => setDelId(null),
  });

  useEffect(() => {
    if (!deleteTarget || deleteMut.isPending) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setDeleteTarget(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [deleteTarget, deleteMut.isPending]);

  const handleCopyCookie = async (acc: AccountItem) => {
    setCopyId(acc.id);
    try {
      const res = await apiFetch<{ cookie_header: string }>(`/admin/accounts/${acc.id}/cookies`);
      await navigator.clipboard.writeText(res.cookie_header);
      toast.success(`Copied cookies for ${acc.label}.`);
    } catch (err) {
      toast.error(`Copy cookies failed: ${(err as Error).message}`);
    } finally {
      setCopyId(null);
    }
  };

  const handleDownloadExtension = async () => {
    setDownloadingExt(true);
    try {
      const res = await fetch("/admin/extension/download");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "muse2apiv2-extension.zip";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success("Downloaded muse2apiv2-extension.zip.");
    } catch (err) {
      toast.error(`Download failed: ${(err as Error).message}`);
    } finally {
      setDownloadingExt(false);
    }
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      const res = await fetch("/admin/accounts/export");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "muse2apiv2-accounts.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success("Exported accounts to muse2apiv2-accounts.json.");
    } catch (err) {
      toast.error(`Export failed: ${(err as Error).message}`);
    } finally {
      setExporting(false);
    }
  };

  const accounts = data?.accounts || [];
  const proxies = proxiesData?.proxies || [];
  const liveEditingAcc = editingAcc
    ? (accounts.find((a) => a.id === editingAcc.id) ?? editingAcc)
    : null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">Accounts</h1>
          <p className="text-sm text-zinc-400">
            Import muse.ai cookies, manage WSS tunnels, quota, proxies, and keep-alive.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            loading={refreshAllMut.isPending}
            onClick={() => refreshAllMut.mutate()}
          >
            <RefreshCw className="h-4 w-4 text-blue-400" />
            Refresh All
          </Button>
          <Button
            variant="outline"
            loading={keepaliveAllMut.isPending}
            onClick={() => keepaliveAllMut.mutate()}
          >
            <HeartPulse className="h-4 w-4 text-emerald-400" />
            Keep-Alive All
          </Button>
          <Button variant="outline" loading={downloadingExt} onClick={handleDownloadExtension}>
            <Puzzle className="h-4 w-4 text-amber-400" />
            Download Extension
          </Button>
          <Button
            variant="outline"
            loading={exporting}
            onClick={handleExport}
            disabled={accounts.length === 0}
          >
            <Download className="h-4 w-4" />
            Export
          </Button>
          <Button
            onClick={() => {
              setSupportedModels(ALL_MODELS);
              setAutoReset(false);
              setModalOpen(true);
            }}
          >
            <Plus className="h-4 w-4" />
            Import Account
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader className="min-h-[60px] flex flex-row items-center justify-between space-y-0">
          <CardTitle>Account Pool ({accounts.length})</CardTitle>
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <div className="py-6 text-sm text-zinc-400">Loading accounts...</div>
          ) : accounts.length === 0 ? (
            <div className="py-10 text-center text-sm text-zinc-500">
              No accounts imported yet. Click{" "}
              <span className="text-zinc-300 font-medium">Import Account</span> to add one.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[950px] table-fixed text-left text-sm">
                <thead>
                  <tr className="border-b border-zinc-800 text-xs text-zinc-400">
                    <th className="py-2 pr-2.5 font-medium">Label</th>
                    <th className="w-[96px] py-2 pr-2.5 font-medium">Status</th>
                    <th className="max-w-[176px] py-2 pr-2.5 font-medium">Models</th>
                    <th className="w-[176px] py-2 pr-2.5 font-medium">Quota Remaining</th>
                    <th className="w-[108px] py-2 pr-2.5 font-medium">WSS Tunnel</th>
                    <th className="w-[92px] py-2 pr-2.5 font-medium">Proxy</th>
                    <th className="w-[78px] py-2 pr-2.5 font-medium">Keep-Alive</th>
                    <th className="w-[60px] py-2 pr-2 font-medium">Enabled</th>
                    <th className="w-[132px] py-2 pl-2 pr-2 font-medium text-right sticky right-0 z-10 bg-zinc-900">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/60">
                  {accounts.map((acc) => {
                    const models =
                      acc.supported_models && acc.supported_models.length > 0
                        ? acc.supported_models
                        : ALL_MODELS;
                    return (
                      <tr key={acc.id} className="group hover:bg-zinc-800/30">
                        <td className="py-3 pr-2.5 min-w-0">
                          <div className="truncate font-medium text-zinc-100" title={acc.label}>
                            {acc.label}
                          </div>
                          <div
                            className="truncate font-mono text-[11px] text-zinc-500"
                            title={`${acc.id} · ${acc.cookie_count} cookies`}
                          >
                            {acc.id} · {acc.cookie_count} cookies
                          </div>
                          {acc.last_reset_at != null &&
                            acc.last_reset_at > 0 &&
                            acc.last_reset_status === "ok" && (
                              <div
                                className="truncate font-mono text-[11px] text-zinc-500"
                                title={`Last Muse reset: ${new Date(acc.last_reset_at * 1000).toLocaleString()}`}
                              >
                                Reset {formatTimeAgo(acc.last_reset_at)}
                              </div>
                            )}
                        </td>
                        <td className="py-3 pr-2.5 min-w-0">
                          <div className="flex flex-wrap items-center gap-1">
                            <Badge
                              variant={
                                acc.status === "healthy"
                                  ? "success"
                                  : acc.status === "expired"
                                    ? "danger"
                                    : acc.status === "resetting"
                                      ? "info"
                                      : "warning"
                              }
                            >
                              {acc.status === "resetting" && (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              )}
                              {acc.status}
                            </Badge>
                            {acc.auto_reset && (
                              <Badge
                                variant="default"
                                className="px-1.5 py-0 text-[10px]"
                                title={`Auto Reset enabled · Last reset: ${formatTimeAgo(acc.last_reset_at || 0)} · Requests: ${acc.requests_since_reset ?? 0}`}
                              >
                                Auto
                              </Badge>
                            )}
                          </div>
                          {acc.last_error && (
                            <div
                              className="mt-1 truncate text-[11px] text-rose-400"
                              title={acc.last_error}
                            >
                              {acc.last_error}
                            </div>
                          )}
                        </td>
                        <td className="py-3 pr-2.5">
                          <div className="flex flex-wrap gap-1">
                            {models.map((m) => (
                              <Badge key={m} variant="default" className="px-1.5 py-0 text-[10px]">
                                {MODEL_LABEL_MAP[m] || m}
                              </Badge>
                            ))}
                          </div>
                        </td>
                        <td className="py-3 pr-2.5">
                          <QuotaBars quota={acc.quota} />
                        </td>
                        <td className="py-3 pr-2.5">
                          {acc.wss_connected ? (
                            <Badge variant="info">
                              <Wifi className="h-3 w-3" /> Connected
                            </Badge>
                          ) : (
                            <span className="text-xs text-zinc-500">Idle</span>
                          )}
                        </td>
                        <td className="py-3 pr-2.5 min-w-0 font-mono text-xs text-zinc-300">
                          {!acc.has_proxy ? (
                            <span className="text-zinc-500">No proxy</span>
                          ) : acc.proxy_ip ? (
                            <div className="truncate" title={acc.proxy_masked}>
                              {acc.proxy_ip}
                            </div>
                          ) : (
                            <div className="truncate" title={acc.proxy_masked}>
                              {acc.proxy_masked}
                            </div>
                          )}
                        </td>
                        <td className="py-3 pr-2.5 whitespace-nowrap text-xs text-zinc-400">
                          {formatTimeAgo(acc.last_keepalive_at)}
                        </td>
                        <td className="py-3 pr-2">
                          <Switch
                            checked={acc.enabled}
                            onCheckedChange={(v) => toggleMut.mutate({ id: acc.id, enabled: v })}
                          />
                        </td>
                        <td className="py-3 pl-2 pr-2 text-right sticky right-0 z-10 bg-zinc-900 group-hover:bg-zinc-800">
                          <div className="inline-flex items-center justify-end gap-1">
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => openEditModal(acc)}
                              title="Edit account"
                            >
                              <Pencil className="h-3.5 w-3.5" />
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              loading={refreshId === acc.id}
                              disabled={acc.status === "resetting"}
                              onClick={() => refreshOneMut.mutate(acc.id)}
                              title="Refresh status, WSS tunnel & quota"
                            >
                              <RefreshCw className="h-3.5 w-3.5" />
                            </Button>
                            <Button
                              size="sm"
                              variant="danger"
                              loading={delId === acc.id}
                              onClick={() => setDeleteTarget(acc)}
                              title="Delete account"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
          <Card className="w-full max-w-lg border-zinc-700 bg-zinc-900">
            <CardHeader>
              <CardTitle>Import Account from Cookie</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-zinc-300">Account Label</label>
                <Input
                  placeholder="e.g. muse-01"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-zinc-300">
                  Cookie Header String or JSON
                </label>
                <Textarea
                  rows={5}
                  className="font-mono text-xs"
                  placeholder="Paste Cookie header string (hatch_sess=...; hatch_vml=...) or JSON array..."
                  value={cookiesRaw}
                  onChange={(e) => setCookiesRaw(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-zinc-300">Proxy (Optional)</label>
                <select
                  value={proxyId}
                  onChange={(e) => setProxyId(e.target.value)}
                  className="h-9 w-full rounded-md border border-zinc-700 bg-zinc-950 px-3 font-mono text-xs text-zinc-200 focus:border-blue-500 focus:outline-none"
                >
                  <option value="">No proxy</option>
                  {proxies.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.proxy_masked}
                      {p.ip ? ` — ${p.ip}` : ""} ({p.status})
                    </option>
                  ))}
                </select>
              </div>
              <SupportedModelsPicker selected={supportedModels} onChange={setSupportedModels} />
              <div className="flex items-center justify-between rounded-md border border-zinc-800 bg-zinc-950/60 px-3 py-2">
                <span className="text-xs font-medium text-zinc-300">
                  Auto Reset (Periodic Reset Muse)
                </span>
                <Switch checked={autoReset} onCheckedChange={setAutoReset} />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <Button variant="ghost" onClick={() => setModalOpen(false)}>
                  Cancel
                </Button>
                <Button
                  loading={createMut.isPending}
                  onClick={() => createMut.mutate()}
                  disabled={!cookiesRaw.trim() || supportedModels.length === 0}
                >
                  Save & Test WSS
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {liveEditingAcc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
          <Card className="w-full max-w-lg border-zinc-700 bg-zinc-900">
            <CardHeader>
              <CardTitle>Edit Account — {liveEditingAcc.label}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-zinc-300">Account Label</label>
                <Input
                  placeholder="e.g. muse-01"
                  value={editLabel}
                  onChange={(e) => setEditLabel(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <label className="text-xs font-medium text-zinc-300">
                    New Cookie String or JSON (Optional)
                  </label>
                  <Button
                    size="sm"
                    variant="outline"
                    loading={copyId === liveEditingAcc.id}
                    onClick={() => handleCopyCookie(liveEditingAcc)}
                    title="Copy current cookie string to clipboard"
                  >
                    <Copy className="h-3.5 w-3.5" /> Copy Cookie String
                  </Button>
                </div>
                <Textarea
                  rows={4}
                  className="font-mono text-xs"
                  placeholder="Leave blank to keep existing cookies..."
                  value={editCookies}
                  onChange={(e) => setEditCookies(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-zinc-300">Proxy</label>
                <select
                  value={editProxyId}
                  onChange={(e) => setEditProxyId(e.target.value)}
                  className="h-9 w-full rounded-md border border-zinc-700 bg-zinc-950 px-3 font-mono text-xs text-zinc-200 focus:border-blue-500 focus:outline-none"
                >
                  <option value="">No proxy</option>
                  {proxies.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.proxy_masked}
                      {p.ip ? ` — ${p.ip}` : ""} ({p.status})
                    </option>
                  ))}
                </select>
              </div>
              <SupportedModelsPicker
                selected={editSupportedModels}
                onChange={setEditSupportedModels}
              />
              <div className="flex items-center justify-between rounded-md border border-zinc-800 bg-zinc-950/60 px-3 py-2">
                <span className="text-xs font-medium text-zinc-300">Enabled in Pool</span>
                <Switch checked={editEnabled} onCheckedChange={setEditEnabled} />
              </div>
              <div className="flex items-center justify-between rounded-md border border-zinc-800 bg-zinc-950/60 px-3 py-2">
                <span className="text-xs font-medium text-zinc-300">
                  Auto Reset (Periodic Reset Muse)
                </span>
                <Switch checked={editAutoReset} onCheckedChange={setEditAutoReset} />
              </div>
              <div className="rounded-md border border-zinc-800/80 bg-zinc-950/40 px-3 py-2 text-xs text-zinc-400 space-y-1">
                <div className="flex items-center justify-between">
                  <span>Last Reset</span>
                  <span className="font-mono text-zinc-200">
                    {formatTimeAgo(liveEditingAcc.last_reset_at || 0)}
                    {liveEditingAcc.last_reset_status
                      ? ` (${liveEditingAcc.last_reset_status})`
                      : ""}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span>Requests since reset</span>
                  <span className="font-mono text-zinc-200">
                    {liveEditingAcc.requests_since_reset ?? 0}
                  </span>
                </div>
                {liveEditingAcc.last_reset_error && (
                  <div
                    className="truncate text-[11px] text-rose-400"
                    title={liveEditingAcc.last_reset_error}
                  >
                    {liveEditingAcc.last_reset_error}
                  </div>
                )}
              </div>
              <div className="flex items-center justify-between gap-2 pt-2">
                <Button
                  variant="outline"
                  loading={liveEditingAcc.status === "resetting"}
                  disabled={liveEditingAcc.status === "resetting"}
                  onClick={() => setResetTarget(liveEditingAcc)}
                  title="Reset Muse VM"
                >
                  <RotateCcw className="h-3.5 w-3.5 text-amber-400" />
                  Reset Muse
                </Button>
                <div className="flex items-center gap-2">
                  <Button variant="ghost" onClick={() => setEditingAcc(null)}>
                    Cancel
                  </Button>
                  <Button
                    loading={editMut.isPending}
                    onClick={() => editMut.mutate()}
                    disabled={!editLabel.trim() || editSupportedModels.length === 0}
                  >
                    Save Changes
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {resetTarget && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
          <Card className="w-full max-w-md border-zinc-700 bg-zinc-900">
            <CardHeader>
              <CardTitle>Reset Muse — {resetTarget.label}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <p className="text-sm text-zinc-300 leading-relaxed">
                This will permanently delete chat history, files, and active tasks on the{" "}
                <span className="font-medium text-white">muse.ai</span> VM for this account. Any
                in-flight <code className="font-mono text-xs text-zinc-200">/v1/*</code> requests
                will be drained (up to 30s) before resetting.
              </p>
              <div className="flex justify-end gap-2 pt-2">
                <Button
                  variant="ghost"
                  onClick={() => setResetTarget(null)}
                  disabled={resetMuseMut.isPending}
                >
                  Cancel
                </Button>
                <Button
                  variant="danger"
                  loading={resetMuseMut.isPending}
                  onClick={() => resetMuseMut.mutate(resetTarget.id)}
                >
                  Confirm Reset
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {deleteTarget && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs"
          onClick={() => {
            if (!deleteMut.isPending) setDeleteTarget(null);
          }}
        >
          <Card
            className="w-full max-w-md border-zinc-700 bg-zinc-900"
            onClick={(e) => e.stopPropagation()}
          >
            <CardHeader>
              <CardTitle>Delete Account — {deleteTarget.label}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <p className="text-sm text-zinc-300 leading-relaxed">
                Are you sure you want to delete account{" "}
                <span className="font-medium text-white">{deleteTarget.label}</span> (
                <code className="font-mono text-xs text-zinc-200">{deleteTarget.id}</code>)? This
                will permanently remove its saved cookies, close its active WSS tunnel, and remove
                it from the account pool.
              </p>
              <div className="flex justify-end gap-2 pt-2">
                <Button
                  variant="ghost"
                  onClick={() => setDeleteTarget(null)}
                  disabled={deleteMut.isPending}
                >
                  Cancel
                </Button>
                <Button
                  variant="danger"
                  loading={deleteMut.isPending}
                  onClick={() => deleteMut.mutate(deleteTarget.id)}
                >
                  Confirm Delete
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
