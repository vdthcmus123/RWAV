// Tuần 13: một lỗi ở một khung không làm đen cả trang — hiện thông báo, cho thử lại hoặc tải lại.
import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
  /** đổi giá trị này (VD đường dẫn trang) để tự xoá lỗi cũ */
  resetKey?: string;
  /** khung nhỏ (một panel) thay vì cả trang */
  compact?: boolean;
  label?: string;
}

interface State {
  error: Error | null;
  key?: string;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, key: this.props.resetKey };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    return props.resetKey !== state.key ? { error: null, key: props.resetKey } : null;
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("[RWAV] lỗi giao diện:", error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    if (this.props.compact) {
      return (
        <div role="alert" className="grid h-full min-h-24 place-items-center rounded-lg border border-rose-400/20 bg-rose-500/[0.05] p-4 text-center">
          <div>
            <p className="text-[13px] text-rose-200">{this.props.label ?? "Khung này gặp lỗi khi hiển thị"}</p>
            <button onClick={() => this.setState({ error: null })} className="mt-2 rounded-md border border-white/10 px-2.5 py-1 text-xs text-slate-200 hover:bg-white/[0.06]">Thử lại</button>
          </div>
        </div>
      );
    }
    return (
      <div role="alert" className="grid min-h-[60vh] place-items-center p-6">
        <div className="max-w-lg rounded-xl border border-rose-400/25 bg-panel p-6 text-center">
          <p className="text-lg font-semibold text-white">Trang này gặp lỗi khi hiển thị</p>
          <p className="mt-2 text-[13px] text-slate-400">
            Các trang khác vẫn dùng bình thường. Thử lại; nếu vẫn lỗi, tải lại trang hoặc gửi nội dung dưới đây cho người phát triển.
          </p>
          <pre className="mt-3 max-h-40 overflow-auto rounded-lg bg-black/30 p-3 text-left text-[11.5px] text-rose-200">{error.message}</pre>
          <div className="mt-4 flex justify-center gap-2">
            <button onClick={() => this.setState({ error: null })} className="rounded-lg bg-sky-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-400">Thử lại</button>
            <button onClick={() => location.reload()} className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-slate-200 hover:bg-white/[0.06]">Tải lại trang</button>
          </div>
        </div>
      </div>
    );
  }
}
