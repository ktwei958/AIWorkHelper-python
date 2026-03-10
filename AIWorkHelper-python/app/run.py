from __future__ import annotations

import multiprocessing

import uvicorn

from app.config import get_settings


def run_server(port: int) -> None:
    settings = get_settings()
    # 与 Java 版保持一致：HTTP 与 WebSocket 使用两个端口分别监听。
    uvicorn.run("app.main:app", host=settings.server_host, port=port, log_level="info")


def main() -> None:
    settings = get_settings()

    # 启动两个独立进程，分别承载 REST 与 WS。
    # 两个进程都运行同一个 FastAPI 应用，只是监听端口不同。
    http_process = multiprocessing.Process(target=run_server, args=(settings.server_port,), daemon=True)
    ws_process = multiprocessing.Process(target=run_server, args=(settings.websocket_port,), daemon=True)

    http_process.start()
    ws_process.start()

    http_process.join()
    ws_process.join()


if __name__ == "__main__":
    main()
