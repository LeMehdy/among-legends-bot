from game.texts import Texts
from music.queue import Track
from music.texts import now_playing_spec, queue_spec
def test_specs_are_pure_and_render_text():
 texts=Texts({"music_now_title":"Lecture","music_now":"{title} {progress} {elapsed}/{duration}","music_current":"En cours","music_upcoming":"À suivre","music_queue_title":"File","music_empty":"Vide","music_total":"Total {duration}"})
 t=Track("Chanson","url",None,90,1,"Joueuse")
 assert now_playing_spec(t,texts,45).description=="Chanson " + "▬"*10 + "🔘" + "▬"*9 + " 00:45/01:30"
 assert queue_spec(t,[],90,texts).fields[0][0]=="En cours"
