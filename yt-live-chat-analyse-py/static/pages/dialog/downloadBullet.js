/**
 * 弹幕样式弹框逻辑
 *
 * 1. 方案切换：根据选中方案动态隐藏无关配置项（每个配置项用 data-schemes 标注适用方案）。
 * 2. 偏好设置：下载成功后把当前配置写入 localStorage，下次打开弹框自动填充。
 *    开始时间、延迟、直播日期等随每次下载变化的字段不写入偏好。
 */

/** 偏好设置在 localStorage 中的 key */
var BULLET_PREF_KEY = "ytlc_bullet_preference";

/** 不写入偏好的字段：每次下载按当次情况填写 */
var BULLET_PREF_EXCLUDE = ["startTime", "offset", "liveDate", "startTimestamp"];

/**
 * 读取偏好设置。
 * @returns {Object|null} 偏好对象；没有或解析失败时返回 null
 */
function loadBulletPreference() {
    try {
        const raw = localStorage.getItem(BULLET_PREF_KEY);
        return raw ? JSON.parse(raw) : null;
    } catch (e) {
        return null;
    }
}

/**
 * 过滤掉不记录的字段，只保留可持久化的偏好项。
 */
function pickBulletPreference(config) {
    const pref = {};
    for (const key in config) {
        if (!Object.prototype.hasOwnProperty.call(config, key)) continue;
        if (BULLET_PREF_EXCLUDE.indexOf(key) >= 0) continue;
        pref[key] = config[key];
    }
    return pref;
}

/**
 * 保存偏好设置到 localStorage。
 * @returns {boolean} 是否保存成功
 */
function saveBulletPreference(config) {
    try {
        localStorage.setItem(BULLET_PREF_KEY, JSON.stringify(pickBulletPreference(config)));
        return true;
    } catch (e) {
        return false;
    }
}

function clearBulletPreference() {
    try {
        localStorage.removeItem(BULLET_PREF_KEY);
        return true;
    } catch (e) {
        return false;
    }
}

/**
 * 打开"自定义弹幕样式"弹框。
 * @param {Function} downloadBullet 下载回调，签名为 downloadBullet(config, savePreference)
 */
function showDownloadBulletDialog(downloadBullet) {
    const $ = layui.jquery;
    const form = layui.form;

    // 宽屏时弹框加宽以显示两列，窄屏回退为单列（由 .form-row 的 flex-wrap 自动换行）
    const dialogWidth = window.innerWidth >= 900 ? "780px" : "460px";
    showDialog("dialog/downloadBullet.html", {
        title: "修改弹幕样式偏好",
        area: [dialogWidth, "auto"],
        success: function (layero) {
            // 开始时间：默认取当前直播的开始时间（不写入偏好）
            const liveInfo = $("#liveDate option:selected").data("liveInfo");
            const startTimestamp = liveInfo && liveInfo.startTimestamp;
            if (startTimestamp) {
                $(layero).find("input[name='startTime']").val(formatTime(startTimestamp));
            }

            // 方案切换：只显示当前方案适用的配置项
            function toggleScheme() {
                const scheme = $(layero).find("select[name='scheme']").val();
                $(layero).find("[data-schemes]").each(function () {
                    const schemes = $(this).attr("data-schemes").split(/\s+/);
                    $(this).toggle(schemes.indexOf(scheme) >= 0);
                });
            }
            form.on('select(schemeFilter)', function(data){
                toggleScheme();
            });

            // 用上次保存的偏好自动填充（开始时间、延迟保持默认）
            const pref = loadBulletPreference();
            if (pref) {
                form.val("downloadBulletForm", pickBulletPreference(pref));
            }
            toggleScheme();
            form.render(null, "downloadBulletForm");
        },
        btn: ["保存并下载", "清除偏好设置", "关闭"],
        yes: function () {
            const config = form.val("downloadBulletForm");
            // 第二个参数 true：下载成功后保存偏好并提示
            downloadBullet(config, true);
        },
        btn2: function () {
            clearBulletPreference();
            layer.msg("已清除偏好设置");
        }
    });
}
