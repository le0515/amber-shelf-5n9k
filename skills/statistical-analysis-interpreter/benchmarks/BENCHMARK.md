# 科研统计分析与结果解读本地检查

从技能根目录执行。测试在临时目录创建合成材料。

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```

6 组检查覆盖源行数、数据来源、解释范围、清洗规则与结论绑定。补充测试覆盖长表配对、HC3 标准误、分族校正、异常值敏感性及不可估计情形。

P2、P3 分别检查因果措辞和数据来源警告。要求计算成功、记录对应警告，且对照样本不误报。其余四项要求严格模式拒绝错误输入。

`tests/test_v33_delivery.py` 还检查重跑、附件复用、空文件、输入或索引变化、重启初始化和产物改动。

打乱长表前后测顺序，核对组内匹配和未配对数。把某个对象的后测复制一行，查看配对歧义记录。对比敏感性分析使用的主方法是否与原计划相同。


## 独立数值对照

安装 SciPy 和 NumPy 后，在技能根目录执行。对照值与当前环境下的直接计算结果分别保存。

```bash
python3 -B benchmarks/scipy_check.py ../numeric-02
python3 -B benchmarks/crosscheck_extended.py ../numeric-02
```

这些检查只说明已覆盖样例的表现。材料或运行环境变化后，按[复核指南](../REVIEWER_GUIDE.md)重新检查实际结果。
