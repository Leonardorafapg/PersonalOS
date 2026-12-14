"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { useToast } from "@/components/providers";
import { Button, Chip, Spinner } from "@/components/ui";
import { api } from "@/lib/api";

type Status = {
  configured: boolean; connected: boolean; state: string | null;
  sent_last_24h: number; limits: { per_day: number };
};
type WaFile = { file_id: number; name: string; size: number; expires_at: string };

const MAX_MB = 32;

export default function WhatsAppPage() {
  const toast = useToast();
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const status = useQuery({ queryKey: ["wa-status"], queryFn: () => api.get<Status>("/whatsapp/status"), retry: false });
  const files = useQuery({ queryKey: ["wa-files"], queryFn: () => api.get<{ files: WaFile[] }>("/whatsapp/files") });
  const reload = () => qc.invalidateQueries({ queryKey: ["wa-files"] });

  const upload = async (file: File) => {
    if (file.size > MAX_MB * 1024 * 1024) return toast.error(new Error(`O arquivo passa de ${MAX_MB} MB.`));
    setBusy(true);
    try {
      const res = await fetch(`/api/whatsapp/files?name=${encodeURIComponent(file.name)}`, {
        method: "POST",
        headers: { "Content-Type": file.type || "application/octet-stream" },
        body: file,
      });
      const env = await res.json().catch(() => null);
      if (!res.ok || !env?.ok) throw new Error(env?.error?.message || `Erro ${res.status}`);
      toast.show("Arquivo enviado ao app. Peça ao Claude para mandar.");
      await reload();
    } catch (e) {
      toast.error(e);
    } finally {
      setBusy(false);
    }
  };
  const remove = async (id: number) => {
    try {
      await api.del(`/whatsapp/files/${id}`);
      await reload();
    } catch (e) {
      toast.error(e);
    }
  };

  const s = status.data;
  return (
    <div>
      <header className="pb-3 pt-2">
        <h1 className="text-[28px] font-semibold tracking-tight">WhatsApp</h1>
        <p className="text-sm text-muted">O Claude lê e envia pelo seu número, usando sua instância da Evolution.</p>
      </header>

      <section className="rounded-2xl border border-line bg-surface p-5">
        {status.isLoading ? <Spinner /> : status.error ? (
          <p className="text-sm text-danger">{status.error.message}</p>
        ) : (
          <div className="flex items-center justify-between gap-3">
            <p className="text-sm text-muted">
              {s?.configured
                ? `${s.sent_last_24h} de ${s.limits.per_day} envios nas últimas 24h`
                : "Defina EVOLUTION_URL, EVOLUTION_API_KEY e EVOLUTION_INSTANCE na API."}
            </p>
            <Chip tone={s?.connected ? undefined : "danger"}>{s?.connected ? "conectado" : "desconectado"}</Chip>
          </div>
        )}
      </section>

      <section className="mt-5 rounded-2xl border border-line bg-surface p-5">
        <h2 className="text-[17px] font-semibold tracking-tight">Arquivos para enviar</h2>
        <p className="mt-0.5 text-sm text-muted">Até {MAX_MB} MB cada. São apagados depois de 7 dias.</p>
        <input
          ref={input} type="file" className="hidden"
          onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = ""; }}
        />
        <Button variant="soft" className="mt-4" loading={busy} onClick={() => input.current?.click()}>
          <Upload className="size-4" />Escolher arquivo
        </Button>
        <ul className="mt-3 divide-y divide-line">
          {files.data?.files.map((f) => (
            <li key={f.file_id} className="flex items-center gap-3 py-2.5">
              <span className="min-w-0 flex-1 truncate text-sm">{f.name}</span>
              <span className="text-xs text-faint">{(f.size / 1024 / 1024).toFixed(1)} MB</span>
              <button aria-label={`Apagar ${f.name}`} className="p-2 text-muted" onClick={() => remove(f.file_id)}>
                <Trash2 className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
