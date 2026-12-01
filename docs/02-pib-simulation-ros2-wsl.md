# 2. pib-Simulation mit ROS 2 in WSL starten

isento liefert im Repo [pib-backend](https://github.com/pib-rocks/pib-backend) das
ROS-2-Paket `ros_packages/pibsim_webots`: pib-Modell, Welt, Treiber und Demo-Aufnahmen.
Es ist für Linux gebaut. Unter Windows läuft es so:

- **Windows:** Webots R2025a (siehe [Anleitung 1](01-webots-windows.md))
- **WSL2 mit Ubuntu 24.04:** ROS 2 Jazzy, `webots_ros2`, das Paket `pibsim_webots`
- Der Launch startet Webots automatisch auf der Windows-Seite.

Auf dem Raspberry des pib läuft die Simulation nicht: Webots gibt es für Linux nur
als x86-64-Version.

Speicherbedarf: Die WSL-Festplatte wächst durch Ubuntu und ROS 2 auf ca. 5 GB.

## 1. WSL mit Ubuntu

PowerShell **als Administrator**:
```powershell
wsl --install -d Ubuntu-24.04
```
Beim ersten Start Benutzername und Passwort anlegen. Alle folgenden Befehle laufen
in Ubuntu als **normaler Benutzer** (Eingabeaufforderung endet auf `$`, nicht `#`).
Steht dort `#` oder erscheinen Meldungen wie `-sh: source: not found`, zuerst `bash`
eingeben.

## 2. ROS 2 Jazzy

```bash
sudo apt update && sudo apt install -y software-properties-common curl git
sudo add-apt-repository -y universe

export ROS_APT_SOURCE_VERSION=$(curl -s https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest | grep -F "tag_name" | awk -F\" '{print $4}')
curl -L -o /tmp/ros2-apt-source.deb "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ROS_APT_SOURCE_VERSION}/ros2-apt-source_${ROS_APT_SOURCE_VERSION}.$(. /etc/os-release && echo $VERSION_CODENAME)_all.deb"
sudo dpkg -i /tmp/ros2-apt-source.deb

sudo apt update
sudo apt install -y ros-jazzy-ros-base ros-jazzy-webots-ros2 \
  ros-jazzy-rosbag2-storage-default-plugins python3-colcon-common-extensions
```
Eine laufende `apt`-Installation nie abbrechen. Falls doch: `sudo dpkg --configure -a`.

## 3. pib-backend holen und reparieren

```bash
cd ~
git clone --depth 1 https://github.com/pib-rocks/pib-backend.git
cd ~/pib-backend/ros_packages/pibsim_webots
sed -i 's#/app/ros2_ws/pibsim_webots/protos/resources/#resources/#' protos/pib.proto
sed -i 's#protos/meshes#protos/resources#g' setup.py
```
Warum: Das Modell verweist auf den Pfad in isentos Docker-Container (`/app/ros2_ws/…`),
und `setup.py` installiert die 3D-Teile aus einem nicht existierenden Ordner. Ohne
diese Korrektur ist pib in Webots unsichtbar.

## 4. Bauen

```bash
mkdir -p ~/pib_sim_ws/src
ln -s ~/pib-backend/ros_packages/pibsim_webots ~/pib_sim_ws/src/
cd ~/pib_sim_ws
source /opt/ros/jazzy/setup.bash
colcon build
```
Erwartet: `Summary: 1 package finished`.

## 5. Netzwerk zwischen WSL und Webots

Der Treiber in WSL verbindet sich über TCP-Port 1234 mit Webots unter Windows.

**Firewall** – PowerShell als Administrator, nur für das interne WSL-Netz:
```powershell
New-NetFirewallRule -DisplayName "Webots aus WSL" -Direction Inbound -Protocol TCP -LocalPort 1234 -RemoteAddress 172.16.0.0/12 -Action Allow
```
Prüfen, ob die Windows-Adresse aus WSL-Sicht im Bereich 172.16–172.31 liegt:
```bash
ip route show default
```

**DNS-Tunneling** – `webots_ros2` liest die Windows-Adresse aus `/etc/resolv.conf`.
Bei aktivem DNS-Tunneling steht dort `10.255.255.254`, der Treiber meldet dann
endlos `Cannot connect to Webots instance`. Prüfen:
```bash
grep nameserver /etc/resolv.conf
```
Lösung: In `C:\Users\<Name>\.wslconfig`
```ini
[wsl2]
dnsTunneling=false
```
dann in PowerShell `wsl --shutdown` und Ubuntu neu öffnen. Jetzt sollte eine
`172.…`-Adresse in `resolv.conf` stehen.

Achtung auf Rechnern mit Docker Desktop, VPN oder Proxy: Die Einstellung gilt für
alle WSL-Distributionen. Dort lieber nicht global ändern, sondern die Adresserkennung
in `/opt/ros/jazzy/lib/python3.12/site-packages/webots_ros2_driver/utils.py` anpassen.
`networkingMode=mirrored` ist für die Simulation nicht nötig und kann Docker-
Host-Networking stören.

**Port belegt (z. B. durch LM Studio)** – Webots nutzt standardmäßig Port 1234,
den auch der lokale Server von LM Studio verwendet. Symptom: `Unknown Webots response
HTTP/1.1 4…`. Prüfen in PowerShell:
```powershell
Get-Process -Id (Get-NetTCPConnection -LocalPort 1234 -State Listen).OwningProcess
```
Lösung: Webots auf Port 1235 legen (in Ubuntu), neu bauen:
```bash
cd ~/pib-backend/ros_packages/pibsim_webots/launch
sed -i 's#WebotsLauncher(world=os.path.join(package_dir, "worlds", "PibSim.wbt"))#WebotsLauncher(world=os.path.join(package_dir, "worlds", "PibSim.wbt"), port="1235")#' pib_launch.py
sed -i 's#robot_name="pib",#robot_name="pib",\n        port="1235",#' pib_launch.py
grep -n "1235" pib_launch.py   # zwei Treffer erwartet
cd ~/pib_sim_ws && colcon build
```
Firewall-Regel dann für Port 1235 statt 1234 anlegen:
```powershell
New-NetFirewallRule -DisplayName "Webots aus WSL 1235" -Direction Inbound -Protocol TCP -LocalPort 1235 -RemoteAddress 172.16.0.0/12 -Action Allow
```

## 6. Starten

```bash
source ~/pib_sim_ws/install/setup.bash
ros2 launch pibsim_webots pib_launch.py
```
Erwartet im Terminal:
```
[pib_driver]: PibDriver ready
[pib]: Controller successfully connected to robot in Webots simulation.
```
Die roten Webots-Meldungen „Too many triangles … unable to cast shadows“ sind harmlos.
Meldet Webots einen Absturz, auf „Wait“ klicken.

## 7. Testen

Zweites Ubuntu-Fenster:
```bash
source /opt/ros/jazzy/setup.bash
ros2 bag play ~/pib-backend/ros_packages/pibsim_webots/demo/moveHead
```
Ebenso `moveArms` und `moveFingers`. Steht die Webots-Uhr auf 0:00:00, Play (▶) drücken.

Eigene Bewegungen: [`ros/pib_bewegen.py`](../ros/pib_bewegen.py)
```bash
python3 ~/pib-reinforced/ros/pib_bewegen.py
```

## Befehlsformat `/joint_trajectory`

- Typ `trajectory_msgs/msg/JointTrajectory`
- `joint_names`: Motornamen wie `turn_head_motor`, `elbow_right`
- `points`: **pro Motor genau ein Punkt**, `positions[0]` = Zielwinkel in Radiant
- 0 rad = Startpose des Modells (Arme oben)

Der echte pib hört auf dasselbe Topic. Ihn aus WSL zu erreichen geht am einfachsten
über rosbridge (WebSocket, Port 9090) mit `roslibpy`, das braucht kein Multicast.

## Fehlerübersicht

| Symptom | Ursache | Lösung |
| --- | --- | --- |
| `source: not found`, `#`-Prompt | root-`sh` statt `bash` | `bash` eingeben, als normaler Benutzer arbeiten |
| `colcon: not found` | Paket fehlt | `sudo apt install python3-colcon-common-extensions` |
| pib unsichtbar, „Unable to find resource /app/…“ | Docker-Pfade im Modell | Schritt 3 |
| `Cannot connect to Webots instance` | falsche Adresse (DNS-Tunneling) oder Firewall | Schritt 5 |
| `Unknown Webots response HTTP/1.1 4…` | anderer Dienst auf Port 1234 (LM Studio) | Webots auf Port 1235, Schritt 5 |
| Webots-Fenster öffnet nicht | Webots nicht im Standardordner | `export WEBOTS_HOME="/mnt/c/Program Files/Webots"` |
| Docker-Build von `pibsim_webots` bricht ab | Tippfehler `twget` im Dockerfile | `wget` – Docker wird hier aber nicht gebraucht |
