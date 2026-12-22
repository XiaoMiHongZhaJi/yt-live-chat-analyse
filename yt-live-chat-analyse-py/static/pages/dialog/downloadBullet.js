
function showDownloadBulletDialog(downloadBullet){
    const $ = layui.jquery;
    const form = layui.form;
    showDialog("dialog/downloadBullet.html", {
        title: "自定义弹幕样式",
        success: function(layero){
            const liveInfo = $("#liveDate option:selected").data("liveInfo");
            let startTimestamp = liveInfo.startTimestamp;
            if(startTimestamp){
                const startTime = formatTime(startTimestamp);
                $(layero).find("input[name='startTime']").val(startTime);
            }
            // 方案切换：只展示当前方案对应的配置项
            function toggleScheme(){
                const scheme = $(layero).find("select[name='scheme']").val();
                $(layero).find("#oldAssOptions").toggle(scheme === "old_ass");
                $(layero).find("#newAssOptions").toggle(scheme === "new_ass");
                $(layero).find("#newSrtOptions").toggle(scheme === "new_srt");
            }
            $(layero).find("select[name='scheme']").on("change", toggleScheme);
            form.render();
            toggleScheme();
        },
        btn: ["下载", "取消"],
        yes: function (){
            const config = form.val("downloadBulletForm");
            downloadBullet(config);
        }
    })
}
