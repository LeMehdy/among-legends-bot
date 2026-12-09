import random, pytest
from music.queue import Track, MusicQueue, SkipVote, format_duration
def t(n): return Track(str(n),"url",None,60,n,str(n))
def test_queue_add_remove_shuffle_and_limit():
 q=MusicQueue(); assert q.add(t(1))==1; assert q.next()==t(1); assert q.current==t(1); q.add(t(2)); assert q.remove(1)==t(2); q.clear(); assert len(q)==0
 for i in range(100): q.add(t(i))
 with pytest.raises(ValueError,match="100"): q.add(t(101))
def test_loop_modes():
 q=MusicQueue(); q.add(t(1)); assert q.next()==t(1); q.loop_mode="piste"; assert q.next()==t(1); q.loop_mode="file"; assert q.next()==t(1)
def test_skip_votes_revalidate_and_requester():
 v=SkipVote(1); assert v.add(2,{1,2,3})==(1,2,False); assert v.add(2,{1,2,3})==(1,2,False); assert v.add(3,{1,2,3})[2]; assert v.add(1,{1,2,3})[2]; v.reset(4); assert v.add(3,{3,4})==(1,1,True)
def test_format_duration(): assert format_duration(65)=="01:05" and format_duration(3661)=="1:01:01"


def test_skip_ignores_single_track_loop():
    from music.queue import MusicQueue, Track
    q = MusicQueue()
    a, b = (Track(t, "https://x/" + t, None, 10, 1, "J1") for t in ("a", "b"))
    q.add(a); q.add(b); q.loop_mode = "piste"
    assert q.next() is a and q.next() is a
    assert q.next(skip=True) is b
