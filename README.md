# NVMe MCP Server

AI Client(Claude Desktop / Narrans Web)에서 자연어로 NVMe 명령을 요청하면,
SSH를 통해 Linux Test PC에서 실행하고 결과를 반환하는 MCP 서버입니다.

## 아키텍처

```
Windows OA PC                          Linux Test PC
┌────────────────────────────────┐      ┌──────────────────────┐
│  Claude Desktop / Narrans Web  │      │                      │
│       │ MCP (stdio/HTTP)       │      │  sshd                │
│       ▼                        │      │                      │
│  nvme-mcp server  ──SSH──────────────▶│  nvme-cli / fio      │
│                   ◀──결과────────────│       │               │
└────────────────────────────────┘      │      SSD             │
                                        └──────────────────────┘
```

## 필수 조건

- **Windows OA PC**: Python 3.10+, OpenSSH (Windows 10+ 기본 포함)
- **Linux Test PC**: sshd 실행 중 (추가 소프트웨어 설치 불필요)
- 두 PC 간 네트워크 연결 (랜선 직결 또는 같은 네트워크)

## 설치

```bash
# 개발 모드 설치
pip install -e .

# 또는 의존성만 설치
pip install -r requirements.txt
```

## 설정

### 1. SSH 키 생성 및 등록

```powershell
# Windows PowerShell
ssh-keygen -t ed25519 -f $env:USERPROFILE\.ssh\id_nvme
ssh-copy-id -i $env:USERPROFILE\.ssh\id_nvme.pub 유저명@192.168.100.2

# 접속 확인
ssh -i ~/.ssh/id_nvme 유저명@192.168.100.2 "nvme list"
```

### 2. 네트워크 연결

SSH로 접속 가능한 모든 Linux PC를 대상으로 할 수 있습니다. 다음 조건만 충족하면 됩니다:

- Windows OA PC → Linux PC 네트워크 도달 가능 (`ping` 성공)
- Linux PC에 sshd 실행 중
- 22번 포트 방화벽 허용
- SSH 키 등록 완료

**지원 시나리오:**

| 유형 | host 예시 | 사용 사례 |
|------|-----------|-----------|
| 랜선 직결 | `192.168.100.2` | 1:1 연결, 독립 네트워크 |
| 내부망 | `10.20.30.100` | 사내 네트워크 공유 PC |
| 호스트네임 | `testpc.lab.com` | DNS 등록된 랩 PC |
| 공인 IP / VPN | `203.0.113.5` | 원격지 테스트 PC |

**랜선 직결 시 네트워크 설정:**

```
Windows OA PC:  192.168.100.1/24
Linux Test PC:  192.168.100.2/24
```

**Ubuntu:**
```bash
sudo ip addr add 192.168.100.2/24 dev eth0
sudo ip link set eth0 up
sudo systemctl enable --now sshd
```

**CentOS:**
```bash
sudo nmcli con mod eth0 ipv4.addresses 192.168.100.2/24
sudo nmcli con mod eth0 ipv4.method manual
sudo nmcli con up eth0
sudo systemctl enable --now sshd
```

> 내부망/원격 PC는 이미 네트워크가 구성되어 있을 테니 sshd 활성화만 확인하면 됩니다.

### 3. hosts.json 설정

```bash
cp hosts.json.example hosts.json
# hosts.json을 편집하여 Linux PC 정보 입력
```

여러 PC를 관리할 수 있습니다. `target` 파라미터로 선택, 생략 시 `default_host` 사용.

```json
{
  "default_host": "dev-pc",
  "hosts": {
    "dev-pc":    {"host": "10.20.30.100",    "user": "eunji"},
    "qa-pc":     {"host": "10.20.30.101",    "user": "qa"},
    "perf-pc":   {"host": "testpc.lab.com",  "user": "perf"},
    "direct-pc": {"host": "192.168.100.2",   "user": "eunji"}
  }
}
```

자연어로 특정 PC 지정:
- "qa-pc에서 SSD 인식 확인해줘" → `nvme_list_devices(target="qa-pc")`
- "perf-pc에서 fio 돌려줘" → `shell_exec("fio ...", target="perf-pc", background=True)`

## 실행

### stdio 모드 (Claude Desktop)

```bash
nvme-mcp
# 또는
python -m nvme_mcp
```

### HTTP 모드 (Narrans Bridge)

```bash
nvme-mcp --transport http --port 8090
```

### Claude Desktop 연동

`%APPDATA%\Claude\claude_desktop_config.json`에 추가:

```json
{
  "mcpServers": {
    "nvme-test-agent": {
      "command": "nvme-mcp",
      "env": {
        "NVME_MCP_HOSTS_FILE": "C:/Users/eunji/nvme_mcp/hosts.json"
      }
    }
  }
}
```

## 환경변수

| 변수 | 기본값 | 설명 |
|------|--------|------|
| `NVME_MCP_SSH_KEY` | `~/.ssh/id_nvme` | SSH 개인키 경로 |
| `NVME_MCP_HOSTS_FILE` | `./hosts.json` (exe 옆) | 호스트 설정 파일 경로 |
| `NVME_MCP_DOWNLOAD_DIR` | `~/nvme_mcp_downloads` | 파일 다운로드 디렉토리 |

## MCP 툴

### `nvme_list_devices(target?)`
NVMe 장치 목록 반환. 다른 툴 사용 전 먼저 실행하여 device 경로 확인.

### `nvme_exec(args, target?, timeout=30)`
`nvme {args}` 실행. LLM이 서브커맨드와 옵션을 조합.

### `shell_exec(command, target?, timeout=30, background=False)`
임의 shell 명령 실행. `background=True`로 장시간 작업(fio 등) 지원.

### `file_read(path, target?, offset=0, limit=200)`
원격 파일 읽기. offset/limit으로 대용량 파일 페이지네이션.

### `file_transfer(remote_path, target?)`
SCP로 원격 파일 다운로드. 로컬 저장 경로 반환.

### `file_upload(local_path, remote_path, target?)`
SCP로 로컬 파일을 Linux PC에 업로드. FW 바이너리, 스크립트, fio job 파일 전송용.

## MCP Prompts (워크플로우 가이드)

| Prompt | 설명 |
|--------|------|
| `fw_update` | SSD 펌웨어 업데이트 절차 (업로드 → 다운로드 → 활성화 → 확인) |
| `fio_benchmark` | fio 성능 벤치마크 절차 (백그라운드 실행 → 결과 읽기) |
| `health_check` | SSD 상태 점검 절차 (SMART, 에러로그, dmesg 등) |

## 사용 예시

| 요청 | 툴 호출 |
|------|---------|
| "SSD 인식 확인해줘" | `nvme_list_devices()` |
| "FW 버전 알려줘" | `nvme_exec("id-ctrl /dev/nvme0")` |
| "FW 업데이트해줘" | `file_upload("C:/fw/fw.bin", "/tmp/fw.bin")` → `nvme_exec("fw-download ...")` → `nvme_exec("fw-activate ...")` |
| "fio 성능 측정해줘" | `shell_exec("fio ...", background=True)` → `file_read(output)` |
| "dmesg에서 에러 찾아줘" | `shell_exec("dmesg \| grep -i nvme")` |
| "결과 파일 받아줘" | `file_transfer("/tmp/result.json")` |

## PyInstaller 빌드 (사이드카 배포)

```bash
pip install -e ".[dev]"
pyinstaller build.spec
# → dist/nvme-mcp.exe
```

번들 배포 시 `hosts.json`을 exe와 같은 폴더에 배치하면 자동으로 인식됩니다.
