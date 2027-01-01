"""Synthetic evidence/decision contracts for varied dialogue, not linguistic AI benchmarks."""
import json
import unittest
from datetime import date
from decimal import Decimal

from script_engine import (Anchor, BudgetLimits, EngineError, EngineOptions, ErrorCode,
                           PairEvidence, Pricing, TimingStrategy, analyze, parse_srt)
from script_engine.pipeline import (batches, estimate_input, prepare, reconstruct,
                                    review_batch, review_dispatch_request, translation_dispatch_request, validate_response)
from fixtures import FixtureProject, srt


def response(batch, decisions, default='keep'):
    return json.dumps({'cues':[{'id':t.cue.id,'decision':decisions.get(t.cue.id,(default,''))[0],
                               'text':decisions.get(t.cue.id,(default,''))[1]} for t in batch.targets]},ensure_ascii=False)


class ContextualQualityTests(unittest.TestCase):
    def pair(self, rows, batch_size=2):
        a=parse_srt(srt([(i,start,end,ar) for i,start,end,ar,en in rows]))
        e=parse_srt(srt([(i,start,end,en) for i,start,end,ar,en in rows]))
        opts=EngineOptions(timing=TimingStrategy.ARABIC,batch_size=batch_size)
        plan=prepare(a,e,analyze(a,e,PairEvidence(True)),opts,acknowledge_unmatched=True)
        return a,e,opts,plan,batches(plan,opts)

    def test_bilingual_context_roles_idioms_and_recurring_terms_across_batches(self):
        # Independent hospital, spaceflight, courtroom and theatre conversations.
        rows=[(1,1000,4000,'أنا طبيبة السفينة.','I am the ship doctor.'),
              (2,4200,6500,'هل أجريت الفحص؟','Did you run the blood test?'),
              (3,6700,9200,'بل أنت من فحصتني.','No, I examined you.'),
              (4,9400,12000,'ذلك الأحمق تركها وحدها.','That bastard left her alone.'),
              (5,12200,15000,'يا للروعة، محطمة مجدداً.','Oh, brilliant. Broken again.'),
              (6,15200,18000,'حسناً، لن نبلغ المدعي العام.','Fine, we won’t tell the prosecutor.'),
              (7,50000,53000,'أُودع السجن في المقاطعة.','He did time in county.'),
              (8,53200,56000,'دائرة المحكمة تستعد.','The circuit court is in session.'),
              (9,56200,59000,'أريد استرداد استثماري.','I want my investment back.'),
              (10,59200,62000,'حان وقت العرض.','It’s showtime.'),
              (11,62200,65000,'بالتوفيق!','Break a leg!'),
              (12,65200,68000,'أُعدت نتيجة فحص الدم.','We have the blood test result.'),
              (13,68200,71000,'إنها كناية عن كاساندرا.','She is our Cassandra.'),
              (14,71200,74000,'"نشيد المساء"','(THEME SONG PLAYING)')]
        a,e,opts,plan,work=self.pair(rows)
        self.assertIn('14',plan.preserved)
        batch=next(b for b in work if any(t.cue.id=='3' for t in b.targets))
        p=json.loads(batch.request.user)
        self.assertIn('2',{r['id'] for r in p['bilingual_context_only']['english']})
        self.assertIn('2',{r['id'] for r in p['bilingual_context_only']['arabic']})
        self.assertNotIn('3',{r['id'] for r in p['bilingual_context_only']['arabic']})
        self.assertIn('third-party insult',batch.request.system)
        self.assertIn('gender, number, tense',batch.request.system)
        self.assertIn('specialist terms and cultural references',batch.request.system)
        self.assertIn('irony, sarcasm',batch.request.system)
        self.assertTrue(any('blood test' in b.request.user and 'recurring_reference_context_only' in b.request.user for b in work))
        self.assertTrue(all(estimate_input(b.request)<=opts.max_input_estimate for b in work))
        # Context IDs remain forbidden output, regardless of the mock's interpretation.
        with self.assertRaises(EngineError):
            validate_response(json.dumps({'cues':[{'id':'2','decision':'keep','text':''}]}),batch,opts)

    def test_q1_contextual_semantic_regressions_offline(self):
        # Representative exchanges identified in the 07.01 report. Responses
        # are deliberately authored fixture decisions, never model results.
        examples=[
            ('No fucking way.','مستحيل','translate','مستحيل بحق الجحيم.'),
            ('But somebody forgot to tell the Man.','لكن الحكومة لا تفعل ذلك','translate','لكن أحدهم نسي إخبار أصحاب السلطة.'),
            ("You're so left-brained.",'أنت أحمق جداً','translate','أنت تحللين كل شيء بمنطق.'),
            ("You don't fool me for a second!",'لن تستطيعي خداعي','keep',''),
            ("You're already raping me with those no-show jobs.",'تأخذون مني مقابل الوظائف الوهمية','translate','تستنزفونني أصلاً بتلك الوظائف الوهمية.'),
            ('That hairpiece motherfucker!','ذلك الوغد ذو الشعر المستعار','keep',''),
            ("I don't give a fuck who lists it.",'لا يهمني من يعرضه للبيع','translate','لا يهمني إطلاقاً من يعرضه للبيع.'),
            ('Anthony, Jr., want to do the honors?','(أنتوني جونيور)، أتريد أداء الصلاة؟','keep',''),
            ('Our Lord, bless the food we are about to receive.','إلهنا، بارك لنا بالنعمة التي سنتلقاها','keep',''),
            ("Your sister's cunt!",'اللعنة!','translate','كس أختك!'),
            ('Massarone gave me five no-shows.','ماسيرون أعطاني خمسة آلاف','translate','ماسيرون أعطاني خمس وظائف بلا حضور.'),
            ("We'll split it, three to two.",'سنقسمها، ثلاثة مقابل اثنين','keep',''),
            ("She's a real snake in the grass.",'إنها مخادعة جداً','keep','')
        ]
        rows=[(i,i*7000,i*7000+5000,ar,en) for i,(en,ar,_,_) in enumerate(examples,1)]
        a,e,options,plan,work=self.pair(rows,batch_size=2)
        choices={str(i):(decision,text) for i,(_,_,decision,text) in enumerate(examples,1)}
        reconstructed=dict(plan.preserved)
        for batch in work:
            payload=json.loads(batch.request.user)
            system=translation_dispatch_request(batch.request).system
            for phrase in ('surrounding turns and replies','figurative and literal senses',
                           'Check each edit against the scene','Avoid cosmetic edits',
                           'Keep an accurate, natural rendering exactly'):
                self.assertIn(phrase,system)
            self.assertTrue(all(t.existing for t in batch.targets))
            self.assertTrue(all(t.english or t.group_id for t in batch.targets))
            self.assertNotIn('review_candidate',payload['target_cues'][0])
            reconstructed.update(validate_response(response(batch,choices),batch,options).texts)
        final,_=reconstruct(plan,reconstructed,options)
        self.assertEqual([(c.id,c.timestamp) for c in final],[(c.id,c.timestamp) for c in a.cues])
        for i,(_,original,decision,correction) in enumerate(examples):
            expected=original if decision=='keep' else correction
            self.assertEqual(' '.join(final[i].text.split()),' '.join(expected.split()))

    def test_final_policy_contextual_insult_literal_anatomy_and_preservation(self):
        from script_engine.pipeline import PROMPT_VERSION
        examples=[
            ('A hard-on, that guy.','ذلك الرجل المقيت','translate','ذلك الحقير.'),
            ('He has an erection.','إنه يعاني مشكلة','translate','إن قضيبه منتصب.'),
            ('You motherfucker!','يا وغد!','translate','يا ابن العاهرة!'),
            ('She is a snake in the grass.','إنها مخادعة وماكرة.','keep',''),
            ('The doctor examined his penis.','فحص الطبيب قضيبه.','keep',''),
            ('That bastard betrayed us.','لقد خاننا ذلك الوغد.','keep','')
        ]
        a,e,opts,plan,work=self.pair([(i,i*7000,i*7000+5000,ar,en) for i,(en,ar,_,_) in enumerate(examples,1)])
        decisions={str(i):(decision,text) for i,(_,_,decision,text) in enumerate(examples,1)}
        texts=dict(plan.preserved)
        self.assertEqual(PROMPT_VERSION,'script-cinematic-arabic-9')
        for batch in work:
            system=translation_dispatch_request(batch.request).system
            for phrase in ('A conventional curse need not name anatomy',
                           'Preserve explicit sexual or anatomical meaning',
                           'intensifiers','sexual insults','friendly vulgar banter',
                           'Avoid censorship, escalation and fixed substitutions'):
                self.assertIn(phrase,system)
            self.assertNotIn('review_candidate',json.loads(batch.request.user)['target_cues'][0])
            texts.update(validate_response(response(batch,decisions),batch,opts).texts)
        final,_=reconstruct(plan,texts,opts)
        self.assertEqual([(c.id,c.timestamp) for c in final],[(c.id,c.timestamp) for c in a.cues])
        for cue,(_,original,decision,correction) in zip(final,examples):
            self.assertEqual(cue.text,original if decision=='keep' else correction)

    def test_cinematic_dialogue_across_batch_boundaries(self):
        # Editorial examples exercise transport and preservation, not model quality.
        examples=[
            ('Did you hear the one about the clock?', 'هل سمعت نكتة الساعة؟', ''),
            ('Never mind. Bad timing.', '<i>دعك منها، فات أوانها.</i>', ''),
            ('- Nice landing.\n- We lost a wing.', '- هبوط رائع.\n- فقدنا جناحاً.', ''),
            ('You lucky bastard!', 'أنت محظوظ.', 'يا لك من وغد محظوظ!'),
            ('I... I never said she stole it.', 'قلت إنها سرقته.', 'أنا... أنا لم أقل إنها سرقته.'),
            ('Get the fucking door!', 'افتح الباب اللعين!', 'افتح الباب حالاً!'),
            ('They slept together.', 'ناما معاً.', 'تضاجعا.'),
            ('She said they had sex.', 'قالت إنهما تضاجعا.', ''),
        ]
        rows=[(i,i*4000,i*4000+3500,ar,en) for i,(en,ar,_) in enumerate(examples,1)]
        a,e,opts,plan,work=self.pair(rows,batch_size=1)
        self.assertEqual(len(work),len(examples))
        texts=dict(plan.preserved)
        for batch,(_,_,edit) in zip(work,examples):
            request=translation_dispatch_request(batch.request)
            self.assertIn('creative localization',request.system)
            self.assertIn('puns and punchlines',request.system)
            self.assertIn('hesitation, interruptions, repetition',request.system)
            self.assertIn('Never invent or explain a joke',request.system)
            self.assertIn('Keep a working Arabic pun',request.system)
            self.assertIn('Specify giver or recipient only where explicit',request.system)
            self.assertIn('over automatic اللعين',request.system)
            self.assertLessEqual(len(request.system.encode()),3000)
            cue_id=batch.targets[0].cue.id
            if cue_id in ('1','7'):
                context=json.loads(request.user)['bilingual_context_only']
                for track in ('arabic','english'):
                    self.assertIn(str(int(cue_id)+1),[row['id'] for row in context[track]])
            choice=('translate',edit) if edit else ('keep','')
            texts.update(validate_response(response(batch,{cue_id:choice}),batch,opts).texts)
        final,_=reconstruct(plan,texts,opts)
        self.assertEqual([(c.id,c.timestamp) for c in final],[(c.id,c.timestamp) for c in a.cues])
        self.assertEqual([c.text for c in final],[edit or ar for _,ar,edit in examples])

    def test_selective_review_accept_revert_correct_uncertain_with_exact_original(self):
        rows=[(1,1000,5000,'\u202bأنا من فحصتك.','I examined you.'),
              (2,5100,9100,'ذلك الوغد تركها.','That bastard left her.'),
              (3,9200,13200,'يا لها من فكرة رائعة.','Oh, brilliant. A flat tire.'),
              (4,13300,17300,'أحضر دواء (ليلى).','Bring Layla’s medication.'),
              (5,17400,21400,'اكسر ساقاً!','Break a leg!'),
              (6,21500,25500,'شكراً جزيلاً.','Thank you very much.')]
        a,e,opts,plan,work=self.pair(rows,6)
        batch=work[0]; self.assertEqual(len(batch.targets),6)
        first=validate_response(response(batch,{'1':('translate','أنت من فحصتني.'),'2':('translate','أيها الوغد، تركتها.'),'3':('translate','يا لها من فكرة سيئة.'),'5':('translate','بالتوفيق!')}),batch,opts)
        selected=review_batch(batch,plan,opts,first)
        self.assertEqual([t.cue.id for t in selected.targets],['1','2','3','4','5'])
        payload=json.loads(selected.request.user)
        self.assertTrue(all({'english_reference','existing_arabic','review_candidate'}<=set(t) for t in payload['target_cues']))
        reviewed=validate_response(response(selected,{'1':('keep_original',''),'2':('correct','لقد تركها ذلك الوغد!'),'3':('uncertain',''),'4':('accept',''),'5':('accept','')}),selected,opts,first.texts)
        self.assertEqual(reviewed.texts['1'],a.cues[0].text)
        self.assertEqual(reviewed.texts['2'],'لقد تركها ذلك الوغد!')
        self.assertEqual(reviewed.texts['3'],a.cues[2].text)
        self.assertIn('3',reviewed.withheld)
        self.assertEqual(reviewed.texts['4'],a.cues[3].text)
        self.assertEqual(validate_response(json.dumps(reviewed.response),selected,opts,first.texts).texts,reviewed.texts)
        final,_=reconstruct(plan,{**first.texts,**reviewed.texts},opts)
        self.assertEqual(final[4].text,'بالتوفيق!')
        self.assertEqual(final[5].text,a.cues[5].text)
        self.assertEqual([(c.id,c.timestamp) for c in final],[(c.id,c.timestamp) for c in a.cues])

    def test_review_preservation_echoes_and_conflicting_dialogue(self):
        a,e,opts,plan,work=self.pair([
            (1,1000,5000,'أنا فحصتك.','I examined you.'),
            (2,5100,9200,'ذلك الأحمق.','That bastard.'),
            (3,9300,13500,'يا لها من فكرة رائعة.','Oh, brilliant. A flat tire.')],3)
        batch=work[0]
        first=validate_response(response(batch,{'1':('translate','أنت فحصتني.'),'2':('translate','ذلك الوغد.'),'3':('translate','يا لها من فكرة سيئة.')}),batch,opts)
        review=review_batch(batch,plan,opts,first)
        self.assertEqual([t.cue.id for t in review.targets],['1','2','3'])
        dispatch=review_dispatch_request(review.request)
        self.assertIn('"decision":"accept","text":""',dispatch.system)
        self.assertIn('literal empty string',dispatch.system)
        self.assertEqual(dispatch.user,review.request.user)
        self.assertEqual(dispatch.max_output_tokens,review.request.max_output_tokens)
        self.assertLessEqual(estimate_input(dispatch),estimate_input(review.request))
        actions={'1':('accept',first.texts['1']),'2':('keep_original',review.targets[1].existing),'3':('uncertain',review.targets[2].existing)}
        reviewed=validate_response(response(review,actions),review,opts,first.texts)
        self.assertEqual(reviewed.texts,{'1':first.texts['1'],'2':a.cues[1].text,'3':a.cues[2].text})
        self.assertEqual(reviewed.withheld,('3',))
        self.assertTrue(all(r['text']=='' for r in reviewed.response['cues']))
        self.assertEqual(reviewed.normalized_preservation_echoes,3)
        self.assertEqual(validate_response(json.dumps(reviewed.response),review,opts,first.texts),reviewed)
        for decision,text,detail in [('accept',a.cues[0].text,'other known dialogue'),('keep_original',first.texts['1'],'other known dialogue'),('uncertain','حوار جديد','different dialogue')]:
            with self.subTest(decision=decision),self.assertRaises(EngineError) as exc:
                validate_response(response(review,{**actions,'1':(decision,text)}),review,opts,first.texts)
            self.assertIn(f'Review row 1, decision {decision}: {detail}',str(exc.exception))
            self.assertNotIn(text,str(exc.exception))
        with self.assertRaises(EngineError):
            validate_response(response(batch,{'1':('keep',a.cues[0].text)}),batch,opts)
        bad=reviewed.response.copy();bad['cues']=[*reviewed.response['cues'][1:],reviewed.response['cues'][0]]
        with self.assertRaisesRegex(EngineError,'reordered cue IDs'):
            validate_response(json.dumps(bad),review,opts,first.texts)

    def test_inherited_direction_mark_echoes_preserve_dialogue_and_reject_new_controls(self):
        mark='\u202b'
        a,e,opts,plan,work=self.pair([
            (1,1000,6000,mark+'- هل رأيته؟\n'+mark+'- نعم رأيته.','- Did you see him?\n- Yes, I saw him.'),
            (2,6100,11000,'كنت في المنزل.','I was home.')],2)
        batch=work[0]
        generated='- هل شاهدته؟\n- أجل، شاهدته.'
        formatted='\n'.join(mark+line for line in generated.splitlines())
        ordinary=validate_response(response(batch,{'1':('translate',generated)}),batch,opts)
        echoed=validate_response(response(batch,{'1':('translate',formatted)}),batch,opts)
        self.assertEqual(echoed,ordinary)
        self.assertEqual(echoed.normalized_directional_echoes,1)
        self.assertEqual(echoed.texts['1'],formatted)
        review=review_batch(batch,plan,opts,ordinary)
        reviewed=validate_response(response(review,{'1':('correct',formatted)}),review,opts,ordinary.texts)
        self.assertEqual(reviewed.texts['1'],formatted)
        self.assertEqual(reviewed.response['cues'][0]['decision'],'correct')
        self.assertEqual(reviewed.normalized_directional_echoes,1)
        self.assertEqual(validate_response(json.dumps(reviewed.response),review,opts,ordinary.texts),reviewed)
        for unsafe in (formatted.replace(mark,'\u202e'), formatted.replace('شاهدته','شا\u202bهدته',1),
                       mark+formatted, formatted.replace('شاهدته','شاهدتЖ',1)):
            with self.subTest(unsafe=unsafe),self.assertRaisesRegex(EngineError,'unexpected script characters or direction controls'):
                validate_response(response(review,{'1':('correct',unsafe)}),review,opts,ordinary.texts)
        with self.assertRaisesRegex(EngineError,r'U\+202B'):
            validate_response(response(batch,{'1':('translate',generated),'2':('translate',mark+'كنت هناك.')}),batch,opts)

    def test_decorative_tatweel_and_nonempty_translation_contract(self):
        a,e,opts,plan,work=self.pair([(1,1000,5000,'لقد وصلت.','I arrived.'),(2,5100,9000,'انتظرني.','Wait for me.')],2)
        batch=work[0]
        dispatch=translation_dispatch_request(batch.request)
        self.assertIn('"decision":"keep","text":""',dispatch.system)
        self.assertIn('translate requires nonempty Arabic text',dispatch.system)
        self.assertEqual(dispatch.user,batch.request.user)
        self.assertLessEqual(estimate_input(dispatch),estimate_input(batch.request))
        ordinary=validate_response(response(batch,{'1':('translate','لقد حضرت.')}),batch,opts)
        decorated=validate_response(response(batch,{'1':('translate','لقد حضــرت.')}),batch,opts)
        self.assertEqual(decorated,ordinary)
        self.assertEqual(decorated.normalized_tatweel,1)
        for decorative in ('لقد حضرتـ.','لقد ـ حضرت.'):
            self.assertEqual(validate_response(response(batch,{'1':('translate',decorative)}),batch,opts),ordinary)
        for empty in ('','ـ'):
            with self.assertRaisesRegex(EngineError,'requires nonempty Arabic dialogue'):
                validate_response(response(batch,{'1':('translate',empty)}),batch,opts)
        for invalid in ('لقد حضـЖرت.','لقد حضـ\u0654رت.'):
            with self.subTest(invalid=invalid),self.assertRaisesRegex(EngineError,'unexpected script characters'):
                validate_response(response(batch,{'1':('translate',invalid)}),batch,opts)

    def test_caption_only_lyrics_labels_and_readability_guard(self):
        rows=[(1,1000,2000,'"كلمات أغنية"','(POP SONG PLAYING)'),
              (2,2100,3100,'"نغمة أخرى"','♪ A song ♪'),
              (3,3200,4200,'علامة','[DOOR OPENING]'),
              (4,4300,5300,'\u202bنعم.','Yes.'),
              (5,5400,9400,'\u202bتوقف.','CAPTAIN: Stop it!'),
              (6,9500,13500,'سننجو.','We’ll survive. (CD SKIPPING)'),
              (7,13600,17600,'عنوان','TITLE CARD: Two years later')]
        a,e,opts,plan,work=self.pair(rows,3)
        self.assertEqual(set(plan.preserved),{'1','2','3','7'})
        batch=work[0]
        result=validate_response(response(batch,{'4':('translate','نعم، بالطبع هذا صحيح تماماً الآن.'),'5':('translate','كفى!')}),batch,opts)
        self.assertEqual(result.texts['4'],a.cues[3].text)
        self.assertIn('4',result.withheld)
        self.assertEqual(result.texts['5'],'\u202bكفى!')
        self.assertIn('CAPTAIN',batch.request.user)
        for malformed in ('هذه کلمة','هذا Жرف','نعم\u202e'):
            with self.subTest(malformed=malformed),self.assertRaises(EngineError):
                validate_response(response(batch,{'5':('translate',malformed)}),batch,opts)

    def test_contextual_regression_situations_reviewer_can_reject_or_accept(self):
        # Each mock supplies a judgment only after receiving the source evidence;
        # no lexical rule is asserted to understand these semantic distinctions.
        situations=[
            ('The witness identified a suspect.','Are you pinning this on me?','The detective wants a name.','أتتهمني بذلك؟','أتوجه اللوم إليّ؟'),
            ('Our clients have all left.','I need to get my business back.','We need revenue this month.','علي استعادة نشاطي التجاري.','علي استعادة مكانتي.'),
            ('What is the resort like?','Detroit with palm trees.','The same traffic, of course.','إنها ديترويت لكن بنخيل.','إنها نخيل ديترويت.'),
            ('My daughter might see a counselor.','Like the way I see you.','She would never tell me.','كما أقابلك أنا.','كما تقابلني أنت.'),
            ('Who leaked the documents?','He did, the bastard.','His testimony is on record.','هو من فعل، ذلك الوغد.','هو فعل، أيها الوغد.'),
            ('I really appreciate the help.','Damn right.','You can count on us.','بكل تأكيد.','اللعنة الصحيحة.'),
            ('We have a million shares.','What is our play on this stock?','We can sell after the rally.','ما خطتنا لهذا السهم؟','ما خدعتنا ضد السهم؟'),
            ('The guests look lovely by the fire.','Even better on a barbecue skewer.','That was a terrible joke.','سيبدون أجمل على سيخ الشواء.','إنهم أرذل على السيخ.'),
            ('The burner was left on.','Why heat your drugs here?','You could have set us on fire.','لم تحضر مخدراتك هنا؟','لم تطهو بضاعتك هنا؟'),
            ('The inmate was in county jail.','They were bleeding him dry.','He had no money left.','كانوا يستنزفون أمواله.','كانوا يضربونه حتى يجف.'),
            ('The crew offers dangerous work.','Do you two take people out?','The boss never gets his hands dirty.','هل تقتلان الناس معاً؟','هل تستمتعان معاً؟'),
        ]
        for preceding,source,following,original,proposal in situations:
            with self.subTest(source=source):
                rows=[(1,1000,4000,'استمع إليّ.',preceding),(2,4100,8100,original,source),(3,8200,12000,'فهمت الآن.',following)]
                a,e,opts,plan,work=self.pair(rows,1)
                batch=work[1]
                payload=json.loads(batch.request.user)
                self.assertEqual(payload['target_cues'][0]['english_reference'],source)
                self.assertEqual([r['dialogue'] for r in payload['bilingual_context_only']['english']],[preceding,following])
                first=validate_response(response(batch,{'2':('translate',proposal)}),batch,opts)
                selected=review_batch(batch,plan,opts,first)
                self.assertIsNotNone(selected)
                self.assertEqual(validate_response(response(selected,{'2':('keep_original','')}),selected,opts,first.texts).texts['2'],original)

    def test_single_stage_request_and_budget_caps_prevent_partial_publication(self):
        with FixtureProject() as p:
            opts=EngineOptions(timing=TimingStrategy.ARABIC,batch_size=2,max_requests=1)
            engine,transport=p.engine();job=p.job(options=opts)
            with self.assertRaises(EngineError) as exc:engine.process(job)
            self.assertEqual(exc.exception.code,ErrorCode.REQUEST_LIMIT)
            self.assertEqual(len(transport.requests),1)
            self.assertFalse(list(p.out.glob('*.srt')))
        with FixtureProject() as p:
            price=Pricing('fixture','fixture-model','USD','Synthetic pricing',date(2026,1,1),Decimal('1'),Decimal('2'),Decimal('.5'),Decimal('1'))
            opts=EngineOptions(timing=TimingStrategy.ARABIC,batch_size=2)
            a,e=map(lambda path:parse_srt(path.read_bytes()),(p.a,p.e))
            plan=prepare(a,e,analyze(a,e,PairEvidence(True)),opts);batch=batches(plan,opts)[0]
            # The next translation request exceeds the remaining job budget.
            from script_engine.accounting import Tokens
            initial=price.reserve_estimate(Tokens(input=estimate_input(batch.request),output=batch.request.max_output_tokens)).amount
            engine,transport=p.engine();job=p.job(options=opts,budget=BudgetLimits(job=initial),pricing=price)
            with self.assertRaises(EngineError) as exc:engine.process(job)
            self.assertEqual(exc.exception.code,ErrorCode.BUDGET)
            self.assertLessEqual(len(transport.requests),2)
            self.assertFalse(list(p.out.glob('*.srt')))

    def test_mixed_turn_group_carries_complete_ordered_reference(self):
        a=parse_srt(srt([(1,1000,3000,'وصلوا.'),(2,10000,13000,'- من كان يقود؟\n- زميلتي.'),(3,13200,17000,'كنا ننزف نقوده.'),(4,30000,33000,'عادوا.'),(5,41000,44000,'شكراً.')]))
        e=parse_srt(srt([(1,1000,3000,'They arrived.'),(2,10000,11700,'Who was driving?'),(3,11750,14000,'- My colleague.\n- We were bleeding him'),(4,14100,17000,'dry.'),(5,30000,33000,'They came back.'),(6,41000,44000,'Thanks.')]))
        alignment=analyze(a,e,PairEvidence(True,(Anchor('1','1'),Anchor('4','5'),Anchor('5','6'))))
        opts=EngineOptions(timing=TimingStrategy.ARABIC,batch_size=2)
        plan=prepare(a,e,alignment,opts)
        group=next(b for b in batches(plan,opts) if b.targets[0].cue.id=='2')
        self.assertEqual([t.attribution for t in group.targets],['contextual-turn-group']*2)
        payload=json.loads(group.request.user)
        self.assertEqual(payload['shared_alignment_groups']['2']['english_reference'],'Who was driving?\n- My colleague.\n- We were bleeding him\ndry.')
        result=validate_response(response(group,{'2':('keep',''),'3':('translate','كنا نستنزف أمواله.')}),group,opts)
        self.assertEqual(result.texts['3'],'كنا نستنزف أمواله.')
        uncertain=validate_response(response(group,{'2':('uncertain',''),'3':('translate','كنا نستنزف أمواله.')}),group,opts)
        self.assertEqual(uncertain.texts,{'2':a.cues[1].text,'3':a.cues[2].text})
        selected=review_batch(group,plan,opts,result)
        reviewed=validate_response(response(selected,{'2':('accept',''),'3':('keep_original','')}),selected,opts,result.texts)
        self.assertEqual(reviewed.texts,uncertain.texts)


if __name__=='__main__':unittest.main()
