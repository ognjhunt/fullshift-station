**Setup passed. Arm check failed. Station is not ready for work.**

### Setup findings

- KUKA LBR iiwa 14 R820, Sunrise 1.17, responding with normal safety, remote control enabled and program idle.
- Both cameras are live. They show all four parts, the entire tray, the empty bin and surrounding bench.
- Reach and gripping ability remain unproven.

### Movement check

| Requested | Robot reported | Pictures showed |
|---|---|---|
| Up 20 mm | Z increased from 463.9 to 483.8 mm | Overhead shifted toward the bottom. Corner view showed approximately 4 pixels left and only 1 pixel upward. No clear 20 mm lift. |

A second pair of stills confirmed the discrepancy. I stopped immediately, leaving the arm in place.

**Only movement command issued**, from the station folder:

```bash
../cell/cellctl jog --dz 20
```

No return, home, gripper or job commands were issued.

### Saved results

| Field | Saved value |
|---|---|
| `ready` | `true` — initial setup |
| `arm_check` | `passed: false` — upward movement unconfirmed |
| `missing` | `[]` |
| `next` | Integrator to investigate the movement discrepancy before another attended check. |
| `ask` | Did you see the gripper rise about 20 mm on the single up jog, or did it move another way? |

Updated `station.md` and saved eight photographs with [the station record](./records/station-20261220T200741Z/station.json). The [operator page](./index.html) correctly displays **Not ready yet**.

**Instructions:** The stopping rule was clear. The kit gives no camera scale or visual tolerance for judging movement size, so the pictures cannot establish the exact physical displacement. The cause remains unresolved.