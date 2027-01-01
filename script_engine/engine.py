"""Engine orchestration. A future backend supplies trusted authorization and paths."""
from __future__ import annotations
from dataclasses import dataclass,field,asdict,replace
from datetime import datetime,timezone
import json
from time import monotonic
from typing import Callable

from .accounting import UsageLedger,UsageSummary,Tokens
from .alignment import Alignment,Discrepancy,analyze
from .contracts import Job,Progress
from .errors import Cancellation,EngineError,ErrorCode
from .pipeline import (PROMPT_VERSION,BatchResult,CueRepair,prompt_version,prepare,batches,
                       translation_dispatch_request,estimate_input,validate_response,reconstruct,split_failed_batch)
from .storage import MemoryBatchCache,JobRegistry,OutputDirectory,OutputReceipt,fingerprint
from .subtitles import read_srt


STRUCTURAL_RESPONSE_ERRORS=(ErrorCode.TARGET_CUE_COUNT,ErrorCode.TARGET_CUE_IDENTITY)
MAX_SUBDIVISION_DEPTH=2
RECOVERY_POLICY='structural-bisection-v1'


@dataclass(frozen=True)
class EngineResult:
    receipt: OutputReceipt
    alignment: Alignment = field(repr=False)
    discrepancies: tuple[Discrepancy,...] = field(repr=False)
    excluded_non_dialogue: tuple[str,...]
    preserved_unattributed: tuple[str,...]
    withheld_cues: tuple[str,...]
    warnings: tuple[tuple[str,str],...]
    usage: UsageSummary
    cached_batches: int
    quality_verified: bool = False


class SubtitleEngine:
    def __init__(self,providers,output: OutputDirectory,*,cache=None,ledger=None,jobs=None):
        self.providers=providers;self.output=output
        self.cache=cache if cache is not None else MemoryBatchCache()
        self.ledger=ledger if ledger is not None else UsageLedger()
        self.jobs=jobs if jobs is not None else JobRegistry()

    def process(self,job: Job,cancellation: Cancellation|None=None,progress: Callable[[Progress],None]|None=None) -> EngineResult:
        cancellation=cancellation if cancellation is not None else Cancellation();cancellation.check()
        if job.options.review:
            raise EngineError(ErrorCode.CONFIGURATION,"Legacy AI Review jobs cannot be executed.")
        adapter=self.providers.adapter(job.selection);config=adapter.config
        if not config.model:raise EngineError(ErrorCode.CONFIGURATION,'Select a model before processing.')
        if not job.id or not job.pair_id:raise EngineError(ErrorCode.CONFIGURATION,'Job and pair identities are required.')
        job.authorization.check(job.id,job.pair_id,job.scope,config,job.reprocess)
        if job.pricing is not None and (job.pricing.provider_id!=config.id or job.pricing.model!=config.model or job.pricing.effective_date>datetime.now(timezone.utc).date()):
            raise EngineError(ErrorCode.CONFIGURATION,'Pricing must correspond to the selected provider and model.')
        arabic=read_srt(job.arabic_path);english=read_srt(job.english_path)
        if job.expected_hashes is not None and job.expected_hashes!=(arabic.sha256,english.sha256):
            raise EngineError(ErrorCode.SOURCE_CHANGED,'Source fingerprints no longer match the authorized job.')
        if arabic.path==english.path or arabic.sha256==english.sha256:raise EngineError(ErrorCode.INCOMPATIBLE,'Both distinct bilingual inputs are required.')
        alignment=analyze(arabic,english,job.evidence)
        plan=prepare(arabic,english,alignment,job.options,acknowledge_unmatched=job.authorization.acknowledge_unmatched)
        work=batches(plan,job.options,config)
        # Exclude execution limits, pricing, credentials themselves and retry policy from content keys.
        provider_key=asdict(config);provider_key.pop('timeout_seconds',None)
        common={'prompt_version':prompt_version(job.options.timing,PROMPT_VERSION),'arabic_sha256':arabic.sha256,'english_sha256':english.sha256,'provider':provider_key,'timing':job.options.timing,'glossary':job.options.glossary,'line_limit':job.options.line_limit,'context_cues':job.options.context_cues,'timeline':asdict(alignment.timeline)}
        if not work[0].compact:common['max_output_tokens']=job.options.max_output_tokens
        key=fingerprint({**common,'pair_id':job.pair_id,'batch_size':job.options.batch_size,'suffix':job.options.suffix,'review':job.options.review,'batches':[fingerprint(b.request.cache_identity()) for b in work]})
        self.output.check_available(arabic,job.options.suffix,job.reprocess)
        self.jobs.claim(key,job.id,job.reprocess)
        receipt=None;requests=len(self.ledger.records(job.id));cached=0;completed=0;withheld=[];texts=dict(plan.preserved)
        phase_total=len(work)
        def report(stage):
            if progress:
                try:progress(Progress(job.id,stage,completed,phase_total,requests,cached))
                except Exception:pass  # Observability must not change processing or publication.
        def dispatch_batch(batch,request,phase,batch_key,depth):
            nonlocal requests
            dispatch_base=translation_dispatch_request(request)
            dispatch=dispatch_base
            repair=None
            active=batch
            for attempt in range(job.options.retry.attempts):
                cancellation.check()
                estimated=Tokens(input=estimate_input(dispatch),output=dispatch.max_output_tokens)
                if requests>=job.options.max_requests:raise EngineError(ErrorCode.REQUEST_LIMIT,'Job request limit reached.')
                reserve_batch=getattr(self.ledger,'reserve_for_batch',None)
                if reserve_batch is None:
                    reservation=self.ledger.reserve(job.id,config.id,config.model,estimated,job.pricing,job.budget,metered=config.metered)
                else:
                    reservation=reserve_batch(batch_key,job.id,config.id,config.model,estimated,job.pricing,job.budget,metered=config.metered)
                if cancellation.cancelled:self.ledger.release_unsent(reservation);cancellation.check()
                confirm=getattr(self.ledger,'confirm_dispatch',None)
                if confirm is not None:
                    try:confirm(reservation)
                    except BaseException:
                        self.ledger.release_unsent(reservation)
                        raise
                requests+=1;start=monotonic();response=None;error=None
                try:
                    response=adapter.generate(dispatch,cancellation)
                    result=validate_response(response.text,active,job.options,wire=True)
                    if repair:result=repair.merge(result,batch,job.options)
                except EngineError as exc:error=exc
                except Exception:error=EngineError(ErrorCode.INVALID_RESPONSE,'Adapter or response validation failed.',uncertain_charge=True)
                detail=None
                if error and error.code in (ErrorCode.INVALID_RESPONSE,*STRUCTURAL_RESPONSE_ERRORS):
                    detail=str(error)
                elif error is None:
                    notes=[]
                    if result.normalized_preservation_echoes:
                        notes.append(f'Canonicalized {result.normalized_preservation_echoes} exact preservation echo(es).')
                    if result.normalized_directional_echoes:
                        notes.append(f'Canonicalized {result.normalized_directional_echoes} inherited direction marker echo(es).')
                    if result.normalized_tatweel:
                        notes.append(f'Canonicalized {result.normalized_tatweel} decorative tatweel run(s).')
                    detail=' '.join(notes) or None
                settlement=dict(duration=monotonic()-start,retry=attempt>0,tokens=response.tokens if response else (error.usage if error else None),pricing=job.pricing,reported_cost=response.reported_cost if response else (error.reported_cost if error else None),error=error.code if error else None,resolved_model=response.resolved_model if response else None,upstream=response.upstream if response else None,phase=phase,response_detail=detail)
                entry={'response':json.dumps(result.response,ensure_ascii=False)} if error is None else None
                durable_settle=getattr(self.ledger,'settle_with_cache',None)
                if durable_settle is not None:
                    durable_settle(reservation,batch_key,entry,uncertain=bool(error and error.uncertain_charge),retry_after=error.retry_after if error else None,**settlement)
                else:
                    self.ledger.settle(reservation,**settlement)
                    if entry is not None:self.cache.put(batch_key,entry)
                cancellation.check()
                if error is None:
                    return result
                may_retry=error.retryable and error.code!=ErrorCode.CANCELLED
                reported_usage=error.usage is not None and error.usage.input is not None and error.usage.output is not None
                if config.metered and error.uncertain_charge and not reported_usage and error.reported_cost is None and response is None and not job.authorization.allow_uncertain_retries:
                    may_retry=False
                if not may_retry:raise error
                exhausted=attempt+1>=job.options.retry.attempts
                # Repeating the same cap after truncation rarely helps. Only
                # subdivide after the authorization and billing checks above.
                if not repair and depth<MAX_SUBDIVISION_DEPTH and ((error.truncated and batch.compact) or
                                                    (exhausted and error.code in STRUCTURAL_RESPONSE_ERRORS)):
                    children=split_failed_batch(batch,plan,job.options)
                    if children:return children
                if exhausted:raise error
                delay=max(job.options.retry.initial_delay*2**attempt,error.retry_after or 0)
                if delay>job.options.retry.maximum_delay:raise error
                if isinstance(error,CueRepair):
                    candidate=error.request(batch,plan,job.options)
                    if estimate_input(candidate.request)<=job.options.max_input_estimate:
                        repair=error
                        active=candidate
                        dispatch_base=candidate.request
                        dispatch=dispatch_base
                if error.code in (ErrorCode.INVALID_RESPONSE,*STRUCTURAL_RESPONSE_ERRORS):
                    if repair:
                        reminder=' Previous candidate exceeded the line limit. Shorten the translation while preserving meaning, tone and speaker turns.'
                    elif batch.compact:
                        reminder=f' Previous response failed validation: {error} Return one compact row for each target ID in order. Check the line limit and speaker turns.'
                    else:
                        ids=json.dumps([t.cue.id for t in batch.targets],ensure_ascii=False)
                        reminder=f' Previous response failed validation: {error} Return valid JSON with exactly these IDs in order: {ids}. Each row has id, decision, text; use only translate, keep, uncertain. translate requires nonempty Arabic dialogue; preservation requires "". Complete every requested row.'
                    revised=replace(dispatch_base,system=dispatch_base.system+reminder)
                    if estimate_input(revised)<=job.options.max_input_estimate:dispatch=revised
                report('retry-wait');cancellation.wait(delay)
            raise AssertionError('retry policy must make at least one attempt')

        def execute(batch,request,phase,depth=0,parent=None,branch=None):
            nonlocal cached
            cancellation.check()
            identity={**common,'phase':phase,'request':request.cache_identity(),'targets':[t.cue.id for t in batch.targets],
                      'reprocessing_job':job.id if job.reprocess else None}
            # Recovery children have a deterministic, distinct namespace
            # linked to their original parent.
            if parent is not None:
                identity.update(recovery_policy=RECOVERY_POLICY,parent_batch=parent,branch=branch)
            batch_key=fingerprint(identity)
            saved=self.cache.get(batch_key)
            if saved and isinstance(saved.get('response'),str):
                try:result=validate_response(saved['response'],batch,job.options)
                except EngineError:pass
                else:cached+=1;report('batch-cached');return result

            marker_key=fingerprint({'recovery_policy':RECOVERY_POLICY,'job':job.id,'batch':batch_key})
            marker=self.cache.get(marker_key) if depth<MAX_SUBDIVISION_DEPTH else None
            def recover(children):
                report('batch-recovering')
                rows=[]
                for branch_index,child in enumerate(children):
                    result=execute(child,child.request,phase,depth+1,batch_key,branch_index)
                    rows.extend(result.response['cues'])
                # The parent must pass the same validator as an ordinary
                # response before it can become a reusable successful batch.
                result=validate_response(json.dumps({'cues':rows},ensure_ascii=False),batch,job.options)
                self.cache.put(batch_key,{'response':json.dumps(result.response,ensure_ascii=False)})
                return result

            if marker:
                children=split_failed_batch(batch,plan,job.options)
                partition=fingerprint([child.request.cache_identity() for child in children])
                if children and marker.get('partition')==partition:
                    return recover(children)
            result=dispatch_batch(batch,request,phase,batch_key,depth)
            if isinstance(result,BatchResult):return result
            # Persist a deterministic partition before requesting children.
            self.cache.put(marker_key,{'partition':fingerprint([child.request.cache_identity() for child in result])})
            return recover(result)

        try:
            report('aligned')
            for batch in work:
                report('batch-processing');result=execute(batch,batch.request,'translation');completed+=1;report('batch-complete')
                withheld.extend(result.withheld)
                texts.update(result.texts)
            cancellation.check();final,warnings=reconstruct(plan,texts,job.options)
            if arabic.overlaps:warnings+=(('arabic','source_timing_overlap'),)
            if english.overlaps:warnings+=(('english','source_timing_overlap'),)
            receipt=self.output.publish(final,arabic,english,job.options.suffix,key,job.reprocess,cancellation)
            report('completed')
            return EngineResult(receipt,alignment,plan.discrepancies,plan.excluded_ids,tuple(plan.preserved),tuple(dict.fromkeys(withheld)),warnings,self.ledger.summary(job.id),cached)
        except EngineError as exc:
            report('cancelled' if exc.code==ErrorCode.CANCELLED else 'failed')
            raise
        finally:self.jobs.finish(key,job.id,receipt.path if receipt else None)
