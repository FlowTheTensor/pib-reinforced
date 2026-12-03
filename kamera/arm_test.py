"""
arm_test.py – fährt die ersten Kalibrier-Haltungen OHNE Kamera an (Fehlersuche).

Damit lässt sich prüfen, ob die Motoren auf mehrere Befehle hintereinander reagieren,
wenn die Kamera nicht läuft. Gleiche Befehle wie kalibrierung_aufnehmen.py.

Aufruf auf dem Pi (pib vorher in Cerebra in die Grundpose bringen):
  python arm_test.py              # Haltungen 1–3, je Enter
  python arm_test.py --anzahl 5
  python arm_test.py --start 2      # gleich mit Haltung 2 beginnen
"""
import argparse
import json
import os
import time

import roslibpy

HIER = os.path.dirname(os.path.abspath(__file__))
ARM = ["shoulder_vertical_right", "shoulder_horizontal_right", "upper_arm_right_rotation",
       "elbow_right", "lower_arm_right_rotation", "wrist_right"]
GRUNDPOSE = {"shoulder_vertical_right": -90, "shoulder_horizontal_right": -90, "upper_arm_right_rotation": 0,
             "elbow_right": 55, "lower_arm_right_rotation": 0, "wrist_right": 0}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--anzahl", type=int, default=3)
    a.add_argument("--start", type=int, default=1, help="mit dieser Haltung beginnen")
    a.add_argument("--posen", default=os.path.join(HIER, "posen_rechts.json"))
    args = a.parse_args()
    posen = json.load(open(args.posen, encoding="utf-8"))["posen"][args.start - 1:args.start - 1 + args.anzahl]

    ros = roslibpy.Ros(host="localhost", port=9090)
    ros.run()
    dienst = roslibpy.Service(ros, "/apply_joint_trajectory", "datatypes/ApplyJointTrajectory")
    gelenkzustand = {}

    def mitlesen(msg):                       # was meldet das Backend zurück?
        for name, p in zip(msg.get("joint_names", []), msg.get("points", [])):
            if p.get("positions"):
                gelenkzustand[name] = p["positions"][0]
    roslibpy.Topic(ros, "/joint_trajectory", "trajectory_msgs/JointTrajectory").subscribe(mitlesen)

    def fahren(pose):
        for motor in ARM:
            wert = float(pose[motor]) * 3.14159265 / 180
            antwort = dienst.call(roslibpy.ServiceRequest({"joint_trajectory": {
                "joint_names": [motor],
                "points": [{"positions": [wert], "velocities": [], "accelerations": [], "effort": [],
                            "time_from_start": {"sec": 0, "nanosec": 1000000}}]}}), timeout=3)
            print(f"  {motor:28s} {pose[motor]:5.0f}°  -> {dict(antwort)}")

    try:
        for nr, p in enumerate(posen, args.start):
            input(f"\nHaltung {nr}: Enter = anfahren ")
            fahren(p)
            time.sleep(2)
            print("  Rückmeldung /joint_trajectory:", {k: round(v, 3) for k, v in gelenkzustand.items() if k in ARM})
    finally:
        input("\nEnter = zurück in die Grundpose ")
        fahren(GRUNDPOSE)
        time.sleep(1)
        ros.terminate()


if __name__ == "__main__":
    main()
