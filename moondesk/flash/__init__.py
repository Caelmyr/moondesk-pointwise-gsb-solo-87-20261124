"""三闪移动单 · 教学月面相机固定像素条纹规避工作台。

子系统围绕一张可重开的“移动单”组织：

1. plan   依据工卡步长与两方向的新增方差上限，给出可承诺的共用步向量；
2. shoot  生成（或导入）三闪同片原照与普通单闪静置原照；
3. save   “保存检查”：原照哈希、两枚小光点的点读/剖线/散布与真实步向量承诺；
4. verify 用另一次同格回照，枚举所有相容的共用步向量并核签。
"""

from .cards import JOB_CARD, load_card
from .store import FlashStore
from .workflow import FlashWorkflow

__all__ = ["JOB_CARD", "load_card", "FlashStore", "FlashWorkflow"]
