import type { AuditLogEntry } from "../types";

interface AuditLogViewProps {
  logs: AuditLogEntry[];
}

function fmtDate(iso: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function AuditLogView({ logs }: AuditLogViewProps) {
  return (
    <div className="overflow-x-auto rounded-xl border border-zinc-800 bg-zinc-900/40">
      <table className="w-full text-left text-xs">
        <thead className="border-b border-zinc-800 bg-zinc-900/80 text-[11px] uppercase tracking-wider text-zinc-400">
          <tr>
            <th className="px-4 py-3">Thời gian</th>
            <th className="px-4 py-3">Người thực hiện</th>
            <th className="px-4 py-3">Hành động</th>
            <th className="px-4 py-3">Mã máy / Gói</th>
            <th className="px-4 py-3">Chi tiết</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-800/70">
          {logs.length === 0 ? (
            <tr>
              <td colSpan={5} className="px-4 py-8 text-center text-zinc-500">
                Chưa có nhật ký hoạt động nào.
              </td>
            </tr>
          ) : (
            logs.map((entry, idx) => (
              <tr key={`${entry.timestamp}-${idx}`} className="hover:bg-zinc-900/60">
                <td className="whitespace-nowrap px-4 py-2.5 text-zinc-400">
                  {fmtDate(entry.timestamp)}
                </td>
                <td className="px-4 py-2.5 font-medium text-zinc-200">{entry.actor}</td>
                <td className="px-4 py-2.5">
                  <span className="rounded bg-zinc-800 px-2 py-0.5 font-mono text-[11px] text-indigo-300">
                    {entry.action}
                  </span>
                </td>
                <td className="px-4 py-2.5 font-mono text-zinc-300">{entry.machine_id}</td>
                <td className="px-4 py-2.5 text-zinc-400">{entry.detail}</td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
