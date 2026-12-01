# Development hardware inventory

The Codex Cloud workspace is the M0 development host. Measure the selected physical hosts before staging and hardware-dependent model qualification or performance benchmarks.

| Machine | Source | CPU and GPU | RAM | OS | Disk |
|---|---|---|---|---|---|
| Codex Cloud | Measured on 2026-12-01 at 16:02 UTC | x86-64 AMD EPYC 9V74. The guest exposes 3 logical CPUs with a cgroup quota equivalent to 2 CPUs. GPU capability is unverified. | The guest reported 10,207,456 KiB total and 9,631,876 KiB available. The cgroup limit was 8,589,934,592 bytes with 76,017,664 bytes in use at sampling time. | Debian GNU/Linux 13.7, kernel 6.18.64 | The filesystem containing `/workspace` reported 8,417,406,976 bytes total and 7,968,452,608 bytes available. |
| Acer Helios Neo 16 | User report | 13th-generation Intel Core i7 HX. Exact CPU SKU and GPU to confirm. | 24 GB DDR5 installed. Available RAM to measure. | To confirm. | Total and available space to measure. |
| Dell server | Blueprint | To measure if in scope. | To measure if in scope. | To confirm if in scope. | To measure if in scope. |
| MacBook Pro | Blueprint | To measure if in scope. | To measure if in scope. | To confirm if in scope. | To measure if in scope. |

The Cloud workspace reported Python 3.12.14 and a reachable Docker server at version 29.9.2. Resource figures are a point-in-time baseline. Use the cgroup limits when planning Cloud workloads.

## Collect a baseline

Run the commands under the relevant OS while the machine is idle. Record the measurement date and use the filesystem intended for development. If additional Dell or Mac hosts are in scope, capture their readings individually.

### Windows PowerShell

The two memory values are in KiB. Disk size and free space are in bytes.

```powershell
Get-CimInstance Win32_Processor | Select-Object Name, AddressWidth
Get-CimInstance Win32_OperatingSystem |
    Select-Object Caption, Version, OSArchitecture, TotalVisibleMemorySize, FreePhysicalMemory
Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' |
    Select-Object DeviceID, Size, FreeSpace
Get-CimInstance Win32_VideoController | Select-Object Name
```

### Linux

```sh
cat /etc/os-release
lscpu
free -k
df -k .
```

### macOS

Use the page size and free and inactive page counts from `vm_stat` as the memory baseline. The disk output uses 1 KiB blocks.

```sh
sw_vers
uname -m
sysctl machdep.cpu.brand_string hw.logicalcpu hw.memsize
vm_stat
df -k .
```
