import asyncio
import logging
import paramiko
from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger("RackMaster.SSHBridge")

class SSHWebBridge:
    """透過 WebSocket 提供瀏覽器端互動式 SSH 終端機"""

    @staticmethod
    async def handle_ssh_session(
        websocket: WebSocket,
        host: str,
        port: int = 22,
        username: str = "root",
        password: str = None,
        key_filename: str = None,
        cols: int = 100,
        rows: int = 30
    ):
        await websocket.accept()

        from core.ssh_security import create_hardened_ssh_client
        client = create_hardened_ssh_client()

        try:
            # 建立 SSH 連線
            logger.info(f"正在連線至 SSH: {username}@{host}:{port}")
            client.connect(
                hostname=host,
                port=port,
                username=username,
                password=password,
                key_filename=key_filename,
                timeout=5.0,
                banner_timeout=5.0,
                allow_agent=True,
                look_for_keys=True
            )

            # 開啟帶 PTY 偽終端的交互式 Shell
            channel = client.invoke_shell(term="xterm-256color", width=cols, height=rows)
            channel.setblocking(False)
            logger.info(f"SSH 終端會話建立成功: {host}")

            loop = asyncio.get_running_loop()

            async def ssh_to_ws():
                """從 SSH 讀取輸出推給前端 WebSocket"""
                while not channel.exit_status_ready():
                    try:
                        if channel.recv_ready():
                            data = channel.recv(4096)
                            if not data:
                                break
                            await websocket.send_text(data.decode("utf-8", errors="replace"))
                        else:
                            await asyncio.sleep(0.02)
                    except Exception:
                        break

            async def ws_to_ssh():
                """接收前端輸入並寫入 SSH Channel"""
                while True:
                    try:
                        msg = await websocket.receive_text()
                        channel.send(msg)
                    except WebSocketDisconnect:
                        break
                    except Exception:
                        break

            # 雙向傳輸
            done, pending = await asyncio.wait(
                [asyncio.create_task(ssh_to_ws()), asyncio.create_task(ws_to_ssh())],
                return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()

        except Exception as e:
            logger.error(f"SSH 連線失敗 ({host}): {e}")
            await websocket.send_text(f"\r\n\x1b[31m[SSH 連線失敗]: {str(e)}\x1b[0m\r\n")
            await asyncio.sleep(1)
        finally:
            client.close()
            try:
                await websocket.close()
            except Exception:
                pass
