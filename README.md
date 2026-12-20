
这是一个java pgsql项目
现在打算使用python flask sqlite 进行重构，重构的代码放在 yt-live-chat-analyse-py
重构内容
1.数据迁移至sqlite
    根据 已有的 pgsql的 建表语句 和 测试数据 ，生成对应的 sqlite的建表语句和测试sql语句，并给出整体的数据迁移方案。
    live_chat_data 数据较大，大约在千万条
    根据当前项目的结构，每年是一个tab页做查询，所以目前打算每年使用一个sqlite文件。如果有更合适的方案也可以提出。
2.java web层迁移至flask
    各个接口与之前行为基本保持一致。同时结合flask sqlite 特点做适当优化
    之前通过cmd调用chat_downloader改为python import 直接调用
    之前使用curl爬取数据，改为使用google api 获取，参考代码在python文件夹中
3.html层本次暂不迁移，以后再做打算。可以读取里面的相关接口作为参考
4.新项目写清注释，统一配置，通俗易懂。
