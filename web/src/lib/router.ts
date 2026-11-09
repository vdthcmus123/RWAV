// Router hash tối giản (#/station/VN-HN-001) — không cần thêm thư viện, chạy được khi mở bản build tĩnh.
import { useSyncExternalStore } from "react";

function current(): string {
  const h = window.location.hash.replace(/^#/, "");
  return h.startsWith("/") ? h : "/";
}

function subscribe(cb: () => void) {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
}

export function useRoute(): { path: string; parts: string[]; query: URLSearchParams } {
  const full = useSyncExternalStore(subscribe, current, () => "/");
  const [path, qs = ""] = full.split("?");
  return { path, parts: path.split("/").filter(Boolean).map(decodeURIComponent), query: new URLSearchParams(qs) };
}

export function navigate(to: string) {
  window.location.hash = to;
}

export function href(to: string) {
  return `#${to}`;
}
