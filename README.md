# OSCP mock exam lab (Proxmox + Ansible)

A self-hosted mock of the OSCP+ exam. Use it before you buy lab time to find out which
parts of the syllabus you can already handle under exam conditions and which need work.

- **Exam set (100 points, 70 to pass, 23 h 45 min):**
  - An Active Directory set of three Windows machines, worth 40 points. It is assumed
    breach: you start with a set of domain credentials.
  - Three Linux standalone machines, worth 20 points each (10 for local, 10 for proof).
- **Practice range:** four more machines worth no points, two Linux and two Windows.
  Use them to measure topics the exam set doesn't cover.
- **Scoreboard:** a web page on the lab network with the exam timer and flag submission.
  When the exam ends it produces the **flag sheet**, your study priorities.
- **Router:** an Ubuntu 24.04 VM that owns the lab VLANs (DHCP, firewall) and runs the
  OpenVPN server. Your Kali VM stays on your own computer and connects over the VPN,
  like the real exam.

There are no walkthroughs or hints anywhere in the user-facing parts. The output of
every `make` command is spoiler-free by default.

> **Spoiler warning.** Everything under `roles/box_*`, `scoring/catalog.yml` and the
> `.secrets/` folder is the answer key. Running a playbook with `LAB_SPOILERS=1` prints
> task names and errors, which also give things away. Stick to this README and the
> `make` commands until you have sat the mock.

---

## What you need

| | |
|---|---|
| Proxmox VE | 8.x or 9.x. Run everything **on the Proxmox host** as root. |
| CPU / RAM | The lab VMs use about 31 GB of RAM and 24 vCPUs. Kali runs on your own computer. |
| Disk | About 350 GB worst case (thin-provisioned disks plus two snapshots per box). |
| Storage | `pve_storage` must support snapshots: `local-lvm` (LVM-thin), ZFS, Ceph, or a directory with qcow2. |
| Internet | Only during the build, which downloads about 7 GB: the Windows Server 2022 evaluation ISO, two Ubuntu cloud images and packages. |
| LAN | The Proxmox host's LAN bridge (`vmbr0`) and one free address on it for the router (`192.168.0.220`), outside your LAN's DHCP range. |
| Kali | Your own Kali VM, on any computer that can reach that address (see below). |

The Windows machines run the 180-day Windows Server evaluation. That is plenty for a
mock; rebuild the lab if it ever expires.

## Network layout

```
   your computer                              your LAN 192.168.0.0/24 (vmbr0)
  +---------------+                 ------+----------------------+----------
  | Kali VM       |                       |                      |
  | tun0          |== OpenVPN udp/1194 ==> router eth0      Proxmox host
  | 192.168.45.10 |                        192.168.0.220     (Ansible, oscp-lab)
  +---------------+                       |
                                          | trunk on vmbr50 (VLAN-aware, no physical port)
                        +-----------------+-----------------+
                  VLAN 150 "exam"                    VLAN 151 "internal"
                  192.168.150.0/24                   172.16.150.0/24
                  router .1, scoreboard .5           router .1
                  exam + practice boxes              AD machines (only reachable by pivoting)
```

- The router is `.1` on both VLANs. It runs DHCP (Kea) with a reservation for every
  box; the Windows boxes also set the same address statically. Its firewall decides
  what crosses it:
  - Kali, over the VPN, reaches the exam VLAN, and exam boxes can connect back to Kali.
  - Nothing reaches the internal VLAN from Kali or from the exam VLAN: you have to pivot.
  - The lab never reaches your LAN. It has internet access (NAT) only while it is being
    built; `make lockdown` (automatic at the end of a build) turns that off.
  - On your LAN, only the Proxmox host gets into the lab (Ansible needs it). The host
    reaches the lab VLANs through routes via the router; it has no address on `vmbr50`.
- The VPN is a split tunnel: only `192.168.150.0/24` goes through it, so Kali keeps its
  own internet connection the whole time.
- Box names and addresses are listed on the scoreboard, the same way the exam control
  panel lists them.

## Build

Copy this folder to the Proxmox host (with `scp -r`, `rsync` or git), for example to
`/root/oscp-lab`. Then, on the host:

```bash
cd /root/oscp-lab && ./bootstrap.sh
```

Before building, review `inventory/group_vars/all/lab.yml`. It has no spoilers, only
infrastructure settings: storage names, your LAN (bridge, network, **gateway**, the
router's address), the lab bridge and VLAN IDs (`vmbr50`, 150 and 151), the VPN, VM IDs
(1500-1554, templates 9150 and 9151) and the exam length. Make sure none of the IDs,
the bridge or the VLANs are already used on your Proxmox host. Then run:

```bash
make build
```

The first build takes 2-3 hours; unattended Windows installs take most of that. It is safe
to re-run if something fails. When it finishes:

1. Every box has fresh random flags.
2. Every box has an `exam-ready` snapshot.
3. The lab is cut off from the internet.
4. Your VPN profile is in `vpn/kali.ovpn`.

## Kali

Kali runs on your own computer, in any VM software, with any network mode that can
reach `192.168.0.220`. Copy the VPN profile from the Proxmox host and connect:

```bash
scp root@<proxmox-host>:/root/oscp-lab/vpn/kali.ovpn .
sudo openvpn kali.ovpn
```

| | |
|---|---|
| Kali's VPN address | `192.168.45.10` (`tun0`). Use it wherever a box needs to reach you. |
| Routed over the VPN | `192.168.150.0/24` only |
| DNS | unchanged; the lab has no DNS server of its own |

Check with `ping 192.168.150.5` or by opening the scoreboard. `oscp-lab vpn` on the
Proxmox host lists connected clients.

- The profile holds a private key. Keep it to yourself.
- More clients (a second laptop, say): add them to `lab_vpn_clients` in `lab.yml` and run
  `make router`. Each gets `vpn/<name>.ovpn`.
- Your Kali VM's own network must not overlap `192.168.45.0/24` or the lab networks.

## Sitting the exam

1. Connect the VPN. From Kali, open **http://192.168.150.5** and press **Start the
   exam**. The timer can't be paused.
2. Submit flags as you find them:
   - the contents of `local.txt` and `proof.txt`;
   - every `MOCK{...}` string you come across.

   `MOCK` flags are worth 0 points, but they tell the flag sheet which techniques you
   used along the way. Submit them all.
3. The scoreboard page lists the self-enforced rules: Metasploit on one target only, no
   automated exploitation tools, no AI assistants.
4. **Reverting a box** is the exam's revert button. On the Proxmox host, run:

   ```bash
   oscp-lab revert <box>
   ```

   - `oscp-lab boxes` lists the names.
   - `oscp-lab revert all` resets everything, domain controller first.
   - Windows boxes need a few minutes after a revert before all their services answer.
   - The scoreboard and the router are never reverted, so your progress and your VPN
     connection are safe.
5. When time runs out, or you choose **Finish now**, the flag sheet opens at `/report`.
   You can download it as Markdown.

## The flag sheet

Every topic of a PEN-200-style syllabus (`scoring/syllabus.yml`, which has no spoilers)
gets one of these labels:

| Label | Meaning |
|---|---|
| **Low priority** | You demonstrated it every time this mock measured it. These are the topics you don't need to focus too hard on. |
| **Review** | Demonstrated, but not every time, only after the time limit, or only in the practice range. |
| **Focus** | Measured and not demonstrated. |
| **Not measured** | This attempt had nothing for it. There is no evidence either way, so study it as normal. |

Topics are listed under their label and grouped by area, with a per-area summary at
the end.

- **Practice boxes:** a practice box counts only once you have captured at least one
  flag on it. Boxes you never touched add nothing to **Focus**.
- **Exam set:** every box counts, as it would in the real exam.

The sheet never says which box a missed topic was on.

The flags you submit are the only evidence the sheet has. If you skip a `MOCK{...}`
flag, the technique behind it may show up as **Focus** even though you used it.

## Another attempt

```bash
make reroll
```

1. Every box goes back to the snapshot taken before any flag existed.
2. Each box gets new random flags and a new `exam-ready` snapshot.
3. The scoreboard archives the previous attempt under **Past attempts** and starts a
   new one.

The machines themselves stay the same. A second attempt measures speed and
consistency more than discovery.

## Commands

| Command | What it does |
|---|---|
| `make build` | Build or finish building the whole lab (idempotent) |
| `make router` | Re-apply the router only: VPN clients, DHCP, firewall. Keeps the internet mode |
| `make reroll` | New flags for a new attempt |
| `make revert BOX=<name\|all>` | Same as `oscp-lab revert` |
| `make status` / `oscp-lab status` | Power state of every lab VM |
| `make lockdown` / `make unlock` | Lab internet off / on (rebuilding boxes needs it on). Kali is not affected |
| `make destroy` | Delete every lab VM (asks for confirmation) |
| `oscp-lab start\|shutdown\|stop <box\|all>` | Power control. `start` boots the router first |
| `oscp-lab vpn` / `oscp-lab firewall` | Connected VPN clients / the router's firewall rules |

## Troubleshooting

- **A step failed.** Run the same command again; most failures are timing (a slow
  download, a Windows reboot). If it keeps failing, `LAB_SPOILERS=1 make build` shows
  the failing task and its error. That output gives away lab internals.
- **The AD machines behave oddly after a revert.** Revert the whole set so the domain
  controller boots first: `oscp-lab revert all`, or revert the domain controller, wait
  a minute, then revert the other two.
- **The VPN connects but the lab doesn't answer.** Check the router is running
  (`oscp-lab status`; `oscp-lab start router`) and that `lan_gateway` in `lab.yml` is your
  LAN's real gateway. Boxes get their address from the router, so start it before them.
- **The VPN doesn't connect.** Kali has to reach `192.168.0.220` on UDP 1194. If your
  computer is on another network, or the address clashes with another device, change
  `router_lan_ip`, delete the router VM (`qm stop 1500 && qm destroy 1500 --purge`) and
  run `make build` again. It recreates the router, the host's routes and the VPN profile.
- **Kerberos clock skew errors from Kali.** Sync Kali's clock with the domain controller
  (for example with `ntpdate`/`rdate` against it). All boxes run on UTC.
- **You need to start over completely:** `make destroy`, then `make build`.

## Limits

- This is not OffSec content and does not reuse any exam machines. The style, scoring
  and rules imitate the OSCP+ format.
- Microsoft Defender is removed from the Windows machines, so antivirus evasion is never
  measured. It shows as **Not measured**.
- The router, the scoreboard VM and the Proxmox host are out of scope. Attacking them
  tells you nothing.
- The real exam VPN also gives you a `192.168.45.x` address. Nothing else about the lab
  network imitates OffSec's.
