from music.source import ytdlp_options, track_from_info
def test_options_and_fake_info():
 opts=ytdlp_options(); assert opts["format"]=="bestaudio/best" and opts["noplaylist"] is True and opts["default_search"]=="ytsearch"
 t=track_from_info({"title":"Chanson","webpage_url":"https://example.test","duration":42},7,"Alice")
 assert (t.title,t.webpage_url,t.stream_url,t.duration_s,t.requester_id,t.requester_name)==("Chanson","https://example.test",None,42,7,"Alice")
