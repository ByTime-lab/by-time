# 本机菜品分类模型

`aiy-food-v1.tflite` 为 [Google AIY Food V1 的 TensorFlow Lite 第 1 版](https://www.kaggle.com/models/google/aiy/tfLite/vision-classifier-food-v1/1)，由 Google 于 2020 年发布。Kaggle 模型目录标注 Apache 2.0 许可，见同目录 [LICENSE](LICENSE)。模型文件只改了文件名。

- [原始归档](https://www.kaggle.com/api/v1/models/google/aiy/tfLite/vision-classifier-food-v1/1/download) 的 SHA-256 为 `804908b019730ed65cc46760e1e219935a1ca3682f13d794c0cab4bb910804d0`。
- 模型的 SHA-256 为 `03dd6d9129501f97be00775d9e17b5d9ad13be730149352adb8f4ca953b7a650`。
- 运行使用已有的 [本机视觉运行库](../pose/SOURCES.md)。中文名称按模型内置标签索引映射。未映射类别或低分结果不显示猜测。
- 模型每次判断一个选区的菜名。食材、份量和营养值另行使用步时的参考配方和用户填写的数据计算。
