"""Deterministic Stage 00.01 checks, independent of local inference."""
import stage00 as base
import stage00_01 as lab


def check():
    _,ar,en=base.load()
    pairs,reverse,groups,windows,scale,offset,_=lab.alignment(ar,en)
    assert sorted(i for group in groups for i in group['arabic_ids'])==list(range(1,776))
    assert sorted(i for group in groups for i in group['english_ids'])==list(range(1,787))
    assert {'arabic_ids':[126,127],'english_ids':[110],'shape':'2:1'} in groups
    assert len([g for g in groups if g['shape']=='arabic-only'])==31
    assert [g['english_ids'] for g in groups if g['shape']=='english-only']==[[572]]
    assert set(base.FOCUS_IDS).issubset({i for w in windows for i in w['arabic_ids']})
    assert sum(len(w['english_ids']) for w in windows if w['subset']=='reused')==63
    assert sum(len(w['english_ids']) for w in windows if w['subset']=='held-out')==53
    converted,timing=lab.convert(en,scale,offset)
    assert len(converted)==786 and timing['overlaps']==0 and timing['maximum_rounding_error_ms']<=0.5
    assert not lab.eligible(ar[125],en[109],pairs,reverse,scale,offset)
    assert lab.replacement_block(ar[437].clean,'قطة مالانغا',{'reason':'candidate is more natural'})
    assert lab.replacement_block('نص عربي','نص آخر',{'reason':'uncertain is safer'})
    assert not lab.replacement_block('عبارة قديمة','عبارة أدق',{'reason':'candidate corrects the meaning'})
    assert lab.format_text('- حسناً\n- نعم', '-Okay.\n-Yes.')=='- حسناً\n- نعم'
    try:lab.format_text('حسناً', '-Okay.\n-Yes.')
    except ValueError:pass
    else:raise AssertionError('Lost two-speaker distinction accepted')
    print('PASS source hashes, complete non-overlapping group coverage, shared and unmatched cue handling, equivalent sample closure, 786 deterministic converted timings and turn validation')


if __name__=='__main__':check()
