"""LeCat desktop launcher.

Starts the local LeCat server and opens it in a native desktop window
(using pywebview when available) or in the default browser as a fallback.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path

# PyInstaller windowed builds start without console streams; some libraries
# (PyMuPDF warnings, traceback printing) write to them, so give them a sink.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from backend.app import make_server
from backend.config import APP_DISPLAY_NAME, APP_NAME, APP_VERSION, app_root, data_dir, load_config, save_config
from backend.stt import cleanup_legacy_vosk_models


def _safe_print(text: str) -> None:
    try:
        print(text)
    except Exception:
        pass


def _write_log(message: str) -> None:
    try:
        folder = data_dir() / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "lecat.log", "a", encoding="utf-8") as fh:
            fh.write(f"[run] {message}\n")
    except Exception:
        pass


def _install_webview_permissions(window) -> None:
    """Allow microphone/clipboard access for LeCat's own local origin without the
    WebView2 permission bar that shows the raw http://127.0.0.1 address."""
    try:
        import time

        native = None
        deadline = time.time() + 20
        while time.time() < deadline:
            native = getattr(window, "native", None)
            if native is not None and getattr(native, "webview", None) is not None:
                break
            time.sleep(0.1)
        if native is None:
            return
        import clr  # type: ignore  # noqa: F401
        import System  # type: ignore  # noqa: F401
        from System import Action

        control = native.webview
        allowed_kinds = {"Microphone", "ClipboardRead"}
        hooked = {"done": False}

        def hook_core(core) -> None:
            if core is None or hooked["done"]:
                return
            hooked["done"] = True

            def on_permission(sender, args) -> None:
                try:
                    uri = str(args.Uri or "")
                    kind = str(args.PermissionKind or "")
                    if not (uri.startswith("http://127.0.0.1:") or uri.startswith("http://localhost:")):
                        return
                    if kind not in allowed_kinds:
                        return
                    state_type = args.State.GetType()
                    args.State = System.Enum.Parse(state_type, "Allow")
                    args.Handled = True
                except Exception:
                    pass

            core.PermissionRequested += on_permission

        def on_ready(sender, args) -> None:
            try:
                if args.IsSuccess and sender.CoreWebView2 is not None:
                    hook_core(sender.CoreWebView2)
            except Exception as exc:
                _write_log(f"webview permission hook failed: {type(exc).__name__}: {exc}")

        def attach() -> None:
            try:
                try:
                    control.CoreWebView2InitializationCompleted += on_ready
                except Exception:
                    pass
                if control.CoreWebView2 is not None:
                    hook_core(control.CoreWebView2)
            except Exception as exc:
                _write_log(f"webview permission hook failed: {type(exc).__name__}: {exc}")

        control.Invoke(Action(attach))
    except Exception as exc:
        _write_log(f"webview permission setup failed: {type(exc).__name__}: {exc}")


def _work_area() -> tuple[int, int, int, int]:
    """Return (x, y, width, height) of the usable desktop area."""
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        # SPI_GETWORKAREA = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
    except Exception:
        pass
    try:
        import tkinter

        root = tkinter.Tk()
        root.withdraw()
        width = root.winfo_screenwidth()
        height = root.winfo_screenheight()
        root.destroy()
        return 0, 0, width, height
    except Exception:
        return 0, 0, 1920, 1080


def _window_geometry() -> tuple[int, int, int, int]:
    """Pick a comfortable window size based on the screen and saved geometry."""
    wx, wy, sw, sh = _work_area()
    cfg = load_config()
    saved = cfg.get("window") if isinstance(cfg.get("window"), dict) else {}
    try:
        width = int(saved.get("width", 0))
        height = int(saved.get("height", 0))
        x = int(saved.get("x", 0))
        y = int(saved.get("y", 0))
        if width >= 800 and height >= 560:
            width = min(width, sw)
            height = min(height, sh)
            x = max(wx, min(x, wx + sw - width))
            y = max(wy, min(y, wy + sh - height))
            return x, y, width, height
    except Exception:
        pass
    width = min(1120, max(900, int(sw * 0.8)))
    height = min(720, max(600, int(sh * 0.8)))
    x = wx + max(0, (sw - width) // 2)
    y = wy + max(0, (sh - height) // 2)
    return x, y, width, height


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description=f"{APP_NAME} — دستیار مطالعه و آموزش")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 = انتخاب خودکار پورت آزاد")
    parser.add_argument("--browser", action="store_true", help="باز کردن در مرورگر پیش‌فرض")
    parser.add_argument("--no-window", action="store_true", help="فقط اجرای سرور بدون پنجره")
    parser.add_argument("--debug", action="store_true", help="نمایش لاگ درخواست‌ها")
    args = parser.parse_args(argv)

    try:
        cleanup_legacy_vosk_models()
    except Exception:
        pass

    web_dir = app_root() / "web"
    server = make_server(host=args.host, port=args.port, web_dir=web_dir, debug=args.debug)
    port = server.server_address[1]
    url = f"http://{args.host}:{port}/"

    thread = threading.Thread(target=server.serve_forever, name="lecat-server", daemon=True)
    thread.start()

    _safe_print(f"{APP_NAME} {APP_VERSION} در حال اجراست: {url}")

    if args.no_window:
        try:
            while thread.is_alive():
                thread.join(timeout=0.5)
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
        return 0

    use_browser = args.browser
    if not use_browser:
        os.environ.setdefault(
            "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
            "--autoplay-policy=no-user-gesture-required --use-fake-ui-for-media-stream",
        )
        try:
            import webview  # type: ignore

            x, y, width, height = _window_geometry()
            window = webview.create_window(
                APP_DISPLAY_NAME,
                url,
                width=width,
                height=height,
                x=x,
                y=y,
                min_size=(860, 560),
            )

            def _on_closing(*_args):
                try:
                    cfg = load_config()
                    cfg["window"] = {
                        "width": int(window.width),
                        "height": int(window.height),
                        "x": int(window.x),
                        "y": int(window.y),
                    }
                    save_config(cfg)
                except Exception:
                    pass

            try:
                window.events.closing += _on_closing
            except Exception:
                pass
            icon_path = ""
            try:
                candidate = Path(sys.executable).with_name("LeCat.ico") if getattr(sys, "frozen", False) else (app_root() / "assets" / "icon.ico")
                if candidate.exists():
                    icon_path = str(candidate)
            except Exception:
                icon_path = ""
            webview.start(func=_install_webview_permissions, args=(window,), icon=icon_path or None)
        except KeyboardInterrupt:
            pass
        except Exception as exc:  # pywebview missing or failed to start
            _write_log(f"desktop window failed: {type(exc).__name__}: {exc}")
            _safe_print(f"پنجره دسکتاپ باز نشد ({exc}); برنامه در مرورگر باز می‌شود.")
            use_browser = True

    if use_browser:
        webbrowser.open(url)
        _safe_print("برای بستن برنامه این پنجره را ببندید یا Ctrl+C بزنید.")
        try:
            while thread.is_alive():
                thread.join(timeout=0.5)
        except KeyboardInterrupt:
            pass

    server.shutdown()
    server.server_close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - last resort logger
        _write_log(f"fatal: {type(exc).__name__}: {exc}")
        raise
