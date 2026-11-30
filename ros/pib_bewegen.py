#!/usr/bin/env python3
"""
pib_bewegen.py – erste eigene Bewegungen für pib (Zwilling oder echter pib)

Schickt Nachrichten auf das ROS-2-Topic /joint_trajectory.
Format, das der pib-Treiber erwartet:
  - joint_names: Liste der Motoren
  - points:      pro Motor genau EIN Punkt, positions[0] = Zielwinkel in Radiant
In Webots ist 0 rad die Startpose des Modells.

Start (Simulation muss laufen):
  source /opt/ros/jazzy/setup.bash
  python3 pib_bewegen.py
"""

import math
import time

import rclpy
from rclpy.node import Node
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint


def grad(winkel: float) -> float:
    """Grad in Radiant umrechnen – Grad sind für Menschen lesbarer."""
    return math.radians(winkel)


class PibSteuerung(Node):
    def __init__(self):
        super().__init__("pib_bewegen")
        self.pub = self.create_publisher(JointTrajectory, "/joint_trajectory", 10)

    def warte_auf_pib(self, timeout: float = 10.0) -> bool:
        """Wartet, bis der pib-Treiber auf dem Topic zuhört."""
        start = time.time()
        while self.pub.get_subscription_count() == 0:
            if time.time() - start > timeout:
                return False
            rclpy.spin_once(self, timeout_sec=0.1)
        return True

    def bewege(self, **gelenke_in_grad: float) -> None:
        """Beispiel: bewege(turn_head_motor=30, elbow_right=-45)"""
        msg = JointTrajectory()
        for name, winkel in gelenke_in_grad.items():
            msg.joint_names.append(name)
            punkt = JointTrajectoryPoint()
            punkt.positions = [grad(winkel)]
            msg.points.append(punkt)
        self.pub.publish(msg)
        self.get_logger().info(f"Bewege: {gelenke_in_grad}")


def main():
    rclpy.init()
    pib = PibSteuerung()

    if not pib.warte_auf_pib():
        pib.get_logger().error("pib-Treiber nicht gefunden. Läuft die Simulation?")
        return

    # 1. Kopf nach links und rechts schauen
    for winkel in (40, -40, 0):
        pib.bewege(turn_head_motor=winkel)
        time.sleep(1.5)

    # 2. Nicken
    for winkel in (20, -20, 0):
        pib.bewege(tilt_forward_motor=winkel)
        time.sleep(1.0)

    # 3. Winken mit dem rechten Ellbogen
    for _ in range(3):
        pib.bewege(elbow_right=-40)
        time.sleep(0.6)
        pib.bewege(elbow_right=0)
        time.sleep(0.6)

    # 4. Alles zurück in die Startpose
    pib.bewege(turn_head_motor=0, tilt_forward_motor=0, elbow_right=0)
    time.sleep(0.5)

    pib.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
