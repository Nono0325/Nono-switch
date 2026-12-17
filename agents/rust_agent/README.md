# `rack-agent-rs` (Rack Master v12.0 Rust Edge Agent)

零外部相依之超輕量 Rust 邊緣遙測與受控代理，專為記憶體受限節點（如 Jetson Nano 4GB / Raspberry Pi 4）設計：
- 單一執行檔約 **400 KB – 1 MB**，常駐記憶體 **~2–3 MB RSS**（相較 Python Agent 節省 ~90% RAM），待機 CPU **< 0.3%**
- 原生支援 **Fail-Closed** `X-Rack-Agent-Token` 恆定時間驗證、`RACK_MASTER_ALLOW_IP` 來源鎖定與 `RACK_BOOTSTRAP_PIN` 防劫持配對

## 編譯與執行（ARM64 / x86_64）
```bash
cd agents/rust_agent
cargo build --release
RACK_MASTER_ALLOW_IP=192.168.50.105 AGENT_ID=jetson_nano ./target/release/rack-agent-rs
```
