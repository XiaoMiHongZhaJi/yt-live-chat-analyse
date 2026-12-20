INSERT INTO public.author_info (id, author_id, first_live_date, first_author_name, last_message, first_message,
                                last_live_date, first_time_text, first_timestamp, last_author_name, last_time_text,
                                last_timestamp, author_image, message_count, all_author_names, author_name_count,
                                update_time, blocked)
VALUES (52575, 'UCZzihg-n5SsmghmJRvHTD9w', '2026-04-11', '拂尘-w6h', '发发', '我是新来的朋友', '2026-05-27', '2:47:00',
        1775921515000000, '拂尘-w6h', '2:48:02', 1779895810000000,
        'https://yt4.ggpht.com/ytc/AIdro_lfDlZnRDxnpWy7BMa5G9EBihF-SmS0I9Fq4mftQx0XB0Q', 2,
        '拂尘-w6h, 火星君, mars.chien_3389, mars.chien-0', 4, '2026-12-20 13:22:37.534880',
        0);

INSERT INTO public.blocked_keywords (id, keywords, blocked_type, update_time)
VALUES (1, '屏蔽', 0, '2025-03-21 07:18:22.000000');

INSERT INTO public.emotes_data (id, emotes_id, images, is_custom_emoji, name, in_use)
VALUES (45, 'UCkszU2WH9gy1mb0dV-11UJg/2sIfY8vIG8z96ALulYDQDQ',
        'https://yt3.ggpht.com/Ar8jaEIxzfiyYmB7ejDOHba2kUMdR37MHn_R39mtxqO5CD4aYGvjDFL22DW_Cka6LKzhGDk', true,
        'face-orange-frowning', true);

INSERT INTO public.hot_list (id, live_date, interval_seconds, count, total_count, start_timestamp, start_second,
                             start_time, end_time, messages)
VALUES (1, '2026-12-19', 300, 104, 104, 1797684737736932, 300, '5:00', '10:00',
        '[["发发hello",5,0],["晚上好发",5,0],["美美美",4,0],["来了",3,0]');

INSERT INTO public.live_chat_data (id, live_date, author_image, author_name, author_id, message, sc_info, sc_amount,
                                   time_in_seconds, time_text, timestamp, emotes_count, blocked)
VALUES (1073063, '2026-08-24',
        'https://yt4.ggpht.com/sryd18yqv9KyLwq9OprdYCXOk0rxZiXHmW9Vx6s2f_FByUyigh418DJ2469JogyZifWbbVP0', '呱呱67373',
        'UC7Is2UqEd5KjcIdyB2W7qZw', '晚上好顶美', 'HK$100.00 #e65100ff', 'HKD 100.0', 998.397, '16:38',
        1787576341249867, 0, 0);


INSERT INTO public.live_info (id, live_date, url, title, img, timeline, summary, mind_map, view_count, like_count,
                              live_chat_count, living_chat_count, srt_count, platform, start_timestamp, duration_time,
                              live_status, download_status, update_time, comment_count)
VALUES (97, '2026-08-29', 'https://www.youtube.com/watch?v=U-mLDNt4hmk', '陈一发儿：~❤吃瓜吃撑了❤~ （20260829）',
        'https://i.ytimg.com/vi/U-mLDNt4hmk/maxresdefault.jpg', '', '', '', 33781, '227', 12944, 0, null, 'y',
        1788007683000000, '2:40:08', '2', '2', '2026-12-20 19:50:50.996000', 32);


INSERT INTO public.live_info_log (id, live_date, url, title, view_count, living_view_count, like_count,
                                  living_chat_count, platform, update_timestamp, live_status, update_time)
VALUES (4, '2026-12-19', 'https://www.youtube.com/watch?v=DYu2nkLhKrc', '陈一发儿：~❤啊年底了❤~ （20261219）', 31738,
        31738, '254', null, 'y', 1797763349288000, '2', '2026-12-20 18:42:29.288000');

INSERT INTO public.log_entity (id, user_id, user_name, ip, method, url, params, return_count, return_content,
                               spend_time, create_time)
VALUES (3, '4e711382', 'admin', '0:0:0:0:0:0:0:1', 'GET', '/api/liveInfo/queryListBySelector', '{}', 159,
        '[{"id":326,"liveDate":"2025-12-31","url":"https://www.youtube.com/watch?v=SSzypJC0Mnk","title":"陈一发儿：~❤怎么2025啥也没干一年又过去了❤~ （20251231）","img":null,"timeline":null,"summary":null,"mindMap":null,"viewC...',
        56, '2026-12-18 14:50:01.707514');

INSERT INTO public.srt_data (id, live_date, serial, start_time, end_time, content) VALUES (22799, '2025-01-13', 1175, '01:17:50,100', '01:17:50,900', '哈喽');

INSERT INTO public.user_entity (id, user_id, user_name, password, create_time, last_login_time, status, update_time) VALUES (6, 'c4be9646', 'gua', '$2a$10$jDu2vr6sPDe88ks07CgZwujxnHBLaNRLvZaiGsBDRws6aPpLKlk.C', '2025-11-06 16:35:40.722449', '2025-11-06 16:35:40.722449', '4', '2025-11-07 14:10:02.733000');

INSERT INTO public.video_info (id, author_id, publish_date, url, title, img, view_count, like_count, platform, duration_time, update_time, comment_count, down_song_status) VALUES (70, '@Chenyifaer288', '2025-06-28', 'https://www.youtube.com/watch?v=nFG7qZvxC3c', '陈一发儿－Die with a smile', 'https://i.ytimg.com/vi/nFG7qZvxC3c/maxresdefault.jpg', 501, '5', 'y', '4:10', '2025-12-31 15:29:20.435744 +00:00', null, '1');

