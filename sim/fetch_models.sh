#!/bin/sh
# Fetch the public robot models the simulated cells use: a part of Google DeepMind's MuJoCo Menagerie (each model has its own licence file).
set -e
cd "$(dirname "$0")/.."
mkdir -p assets
[ -d assets/menagerie ] || git clone -q --depth 1 --filter=blob:none --sparse https://github.com/google-deepmind/mujoco_menagerie assets/menagerie
git -C assets/menagerie sparse-checkout set universal_robots_ur5e universal_robots_ur10e robotiq_2f85 franka_emika_panda ufactory_xarm7 \
  ufactory_lite6 robotstudio_so101 trs_so_arm100 aloha kuka_iiwa_14 kinova_gen3 fanuc_crx5ia unitree_g1 unitree_h1 unitree_z1 \
  hello_robot_stretch_3 agilex_piper low_cost_robot_arm trossen_wx250s flexiv_rizon4 realsense_d435i rainbow_robotics_rby1
echo "models are in assets/menagerie"
