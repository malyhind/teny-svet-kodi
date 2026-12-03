"""OpenType shaping corrections used by the pinned fontFeatures reader.

GPOS5 attaches a mark to a particular component of a ligature. Upstream1.9
only emits a comment for that lookup; preserving source ranges makes the
component choice explicit and retains every original grapheme for pagination.
"""
from __future__ import absolute_import,division,unicode_literals
from .vendor.fontFeatures import Attachment,Routine
from .vendor.fontFeatures.shaperLib.Attachment import find_base_backwards

def attachment_base(rule,buffer,index):
    # Mark attachments cannot jump over a new base to a mark belonging to an
    # earlier syllable. Ignore eligible intervening marks, not whole letters.
    for previous in range(index-1,-1,-1):
        item=buffer[previous]
        if item.glyph in rule.bases:return previous
        if item.category[0]!='mark':return None
    return None

def feature_enabled(item,features):
    if not features:return True
    tags=features if isinstance(features,tuple) else (features,)
    return any(not item.feature_masks.get(tag,False) for tag in tags)

class LookupSlots(list):
    def __init__(self,values=()):
        list.__init__(self,values)
        self.records=list(getattr(values,'records',[(i,lookup) for i,lookups in enumerate(values) if lookups for lookup in lookups]))

def chain_apply(rule,buffer,index,namedclasses):
    """Apply contextual lookup records in their stored OpenType order.

    Temporary tags retain the start/end of the match across nested changes.
    SequenceIndex addresses the CURRENT input sequence at each record, as
    specified by OpenType, rather than the original character or glyph index.
    """
    require_depth=getattr(buffer,'_teny_lookup_depth',0)
    if require_depth>=64:raise ValueError('OpenType contextual lookup recursion')
    if index<0 or index+len(rule.input)>len(buffer):return 0
    flags,marks,attachment,feature=buffer.flags,buffer.markFilteringSet,buffer.markAttachmentSet,buffer.current_feature_mask
    token=object();start_unmasked=buffer.mask[index];inputs=[buffer[index+i] for i in range(len(rule.input))]
    for i,item in enumerate(inputs):item._ctx_tags=set(getattr(item,'_ctx_tags',()))|{(token,i)}
    records=getattr(rule.lookups,'records',[(i,lookup) for i,lookups in enumerate(rule.lookups) if lookups for lookup in lookups])
    buffer._teny_lookup_depth=require_depth+1
    last=None
    try:
        buffer.current_feature_mask=None
        for slot,reference in records:
            routine=getattr(reference,'routine',reference)
            buffer.set_mask(flags,marks,attachment)
            starts=[i for i,item in enumerate(buffer.items) if (token,0) in getattr(item,'_ctx_tags',())]
            start=starts[0] if starts else start_unmasked
            current=[i for i in buffer.mask if i>=start]
            if slot>=len(current):continue
            target=current[slot]
            if not any(t[0] is token for t in getattr(buffer.items[target],'_ctx_tags',())):continue
            buffer.set_mask(routine.flags,routine.markFilteringSet,routine.markAttachmentSet)
            if target not in buffer.mask:continue
            at=buffer.mask.index(target)
            for subrule in candidate_rules(routine,buffer,at,rule.stage,namedclasses):
                buffer.set_mask(subrule.flags or routine.flags,routine.markFilteringSet,routine.markAttachmentSet)
                if target not in buffer.mask:continue
                at=buffer.mask.index(target)
                if subrule.would_apply_at_position(buffer,at,namedclasses=namedclasses):
                    subrule._do_apply(buffer,at,namedclasses=namedclasses);buffer.update();break
        last=max([i for i,item in enumerate(buffer.items) if any(t[0] is token for t in getattr(item,'_ctx_tags',()))] or [start_unmasked-1])
    finally:
        buffer._teny_lookup_depth=require_depth;buffer.current_feature_mask=feature;buffer.set_mask(flags,marks,attachment);buffer.recompute_mask()
        for item in buffer.items:
            if hasattr(item,'_ctx_tags'):item._ctx_tags=set(t for t in item._ctx_tags if t[0] is not token)
    return max(-1,len([i for i in buffer.mask if i<=last])-index-1)

def candidate_rules(routine,buffer,index,stage,namedclasses):
    """Keep table order; index immutable runtime rules by their first glyph.

    PairPos class tables can contain thousands of rules. Testing every pair
    at every input position is unnecessary and makes old hosts unusable.
    """
    if index<0 or index>=len(buffer):return []
    cache=getattr(routine,'_teny_rule_index',None)
    if cache is None:
        from .vendor.fontFeatures.shaperLib.Rule import _expand_slot
        cache={}
        for rule in routine.rules:
            coverage=[rule.bases.keys() if rule.is_cursive else rule.marks.keys()] if isinstance(rule,Attachment) else rule.shaper_inputs()
            if not coverage:continue
            for name in set(_expand_slot(coverage[0],namedclasses)):cache.setdefault((rule.stage,name),[]).append(rule)
        routine._teny_rule_index=cache
    glyph=buffer[index].glyph
    if stage:return cache.get((stage,glyph),[])
    allowed=set(cache.get(('sub',glyph),[])+cache.get(('pos',glyph),[]))
    return [rule for rule in routine.rules if rule in allowed]

def language_routines(shaper,routines,feature=None):
    """An absent LangSys falls back to that script's default, then DFLT."""
    result=[]
    for routine in routines:
        systems=getattr(shaper.plan.fontfeatures,'_teny_language_systems',{}).get(getattr(routine,'_teny_table',None),shaper.plan.fontfeatures.scripts_and_languages)
        script=script_tag(shaper.buffer.script,systems,shaper.script_to_opentype)
        available=systems.get(script,[]);language=shaper.buffer.language or 'dflt'
        if language not in available:language='dflt'
        languages=getattr(routine,'_teny_feature_languages',{}).get(feature,routine.languages)
        if not languages or (script,language) in languages:result.append(routine)
    return result

def script_tag(script,systems,mapping):
    preferred=mapping.get(script,'DFLT')
    if preferred.endswith('2') and preferred[:-1]+'3' in systems:return preferred[:-1]+'3'
    if preferred in systems:return preferred
    old={'Bengali':'beng','Devanagari':'deva','Gujarati':'gujr','Gurmukhi':'guru','Kannada':'knda','Malayalam':'mlym','Oriya':'orya','Tamil':'taml','Telugu':'telu','Myanmar':'mymr'}.get(script)
    if old in systems:return old
    return 'DFLT'

def required_features(plan,buffer):
    from .vendor.fontFeatures.shaperLib.BaseShaper import BaseShaper
    plan.fontfeatures.hoist_languages();result=set()
    for table,systems in getattr(plan.fontfeatures,'_teny_language_systems',{}).items():
        script=script_tag(buffer.script,systems,BaseShaper.script_to_opentype)
        language=buffer.language if buffer.language in systems.get(script,[]) else 'dflt'
        result.update(getattr(plan.fontfeatures,'required_features',{}).get((table,script,language),[]))
    return sorted(result)

def ordered_lookups(lookups):
    grouped={};order=[]
    for routine,feature in lookups:
        if routine not in grouped:grouped[routine]=[];order.append(routine)
        if feature not in grouped[routine]:grouped[routine].append(feature)
    order.sort(key=lambda routine:getattr(routine,'_teny_order',0))
    return [(routine,tuple(grouped[routine])) for routine in order]

class LigatureAttachment(Attachment):
    def __init__(self,components,marks,**kwargs):
        self.component_anchors=components
        bases={name:next((anchor for anchor in reversed(values) if anchor is not None),(0,0)) for name,values in components.items()}
        Attachment.__init__(self,'ligature_component','mark',bases=bases,marks=marks,**kwargs)
    def _anchor(self,buf,index,base_index):
        glyph=buf[base_index];anchors=self.component_anchors[glyph.glyph]
        if not anchors:return None
        starts=getattr(glyph,'component_starts',[]);mark_start=getattr(buf[index],'source_start',None)
        component=len(anchors)-1
        if starts and mark_start is not None:
            component=max([i for i,start in enumerate(starts) if start<=mark_start] or [0])
        return anchors[min(component,len(anchors)-1)]
    def would_apply_at_position(self,buf,index,namedclasses=None):
        if index>=len(buf) or buf[index].glyph not in self.marks:return False
        base=find_base_backwards(self,buf,index)
        return base is not None and self._anchor(buf,index,base) is not None
    def _do_apply(self,buf,index,namedclasses=None):
        base=find_base_backwards(self,buf,index);anchor=self._anchor(buf,index,base);mark=self.marks[buf[index].glyph]
        buf[index].position.xPlacement=anchor[0]-mark[0]
        buf[index].position.yPlacement=anchor[1]-mark[1]
        buf[index].attach_type='mark';buf[index].attach_chain=buf.mask[base]-buf.mask[index]

def mark_to_ligature(parser,lookup):
    routine=Routine(name=parser.getname('MarkToLigature'+parser.gensym()));parser._fix_flags(routine,lookup)
    for subtable in lookup.SubTable:
        if subtable.Format!=1:raise ValueError('Invalid GPOS5 format')
        for cls in range(subtable.ClassCount):
            marks=parser._formatMarkArray(subtable.MarkArray,subtable.MarkCoverage,cls);components={}
            for name,ligature in zip(subtable.LigatureCoverage.glyphs,subtable.LigatureArray.LigatureAttach):
                components[name]=[(record.LigatureAnchor[cls].XCoordinate,record.LigatureAnchor[cls].YCoordinate) if record.LigatureAnchor[cls] is not None else None for record in ligature.ComponentRecord]
            routine.addRule(LigatureAttachment(components,marks,font=parser.font,address=parser.currentLookup,flags=lookup.LookupFlag))
    return routine,[]
