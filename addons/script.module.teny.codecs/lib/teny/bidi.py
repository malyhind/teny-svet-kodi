"""Unicode16 UAX9, through L2. Scalar indices, independent of host Unicode.

The stages follow UAX9; isolating-run/bracket organization was informed by
bidi-js (MIT, Jason Johnston, see resources/text/NOTICE.txt). No JavaScript
or native library is loaded. Layout applies L1 per final line, then L3/L4 to
shaped clusters: it never reverses the scalars within a grapheme/ligature.
"""
from __future__ import absolute_import,division,unicode_literals
from . import unicode_data as ucd

ISOLATES=frozenset(('LRI','RLI','FSI'))
REMOVED=frozenset(('RLE','LRE','RLO','LRO','PDF','BN'))
NEUTRAL=frozenset(('B','S','WS','ON','LRI','RLI','FSI','PDI'))
TRAILING=REMOVED|ISOLATES|frozenset(('PDI','WS','B','S'))
STRONG=frozenset(('L','R','AL'))

def _auto(types,start,end,stop_pdi=False):
    depth=0
    for i in range(start,end):
        value=types[i]
        if value=='B':break
        if value in ISOLATES:depth+=1
        elif value=='PDI':
            if not depth and stop_pdi:break
            depth=max(0,depth-1)
        elif not depth and value in STRONG:return 0 if value=='L' else 1
    return 0

def reorder(levels,indices=None):
    """L2; excluded X9 characters have None levels and are omitted."""
    result=[i for i in (range(len(levels)) if indices is None else indices) if levels[i] is not None]
    if not result:return result
    odd=[levels[i] for i in result if levels[i]%2]
    if not odd:return result
    for level in range(max(levels[i] for i in result),min(odd)-1,-1):
        i=0
        while i<len(result):
            if levels[result[i]]<level:i+=1;continue
            end=i+1
            while end<len(result) and levels[result[end]]>=level:end+=1
            result[i:end]=reversed(result[i:end]);i=end
    return result

def line_levels(result,start,end):
    """L1 applied after wrapping, without recomputing paragraph resolution."""
    levels=list(result['levels']);types=result['types']
    for paragraph in result['paragraphs']:
        lo=max(start,paragraph['start']);hi=min(end,paragraph['end'])
        if lo>=hi:continue
        for i in range(lo,hi):
            if types[i] in ('B','S'):
                levels[i]=paragraph['level'];j=i-1
                while j>=lo and types[j] in TRAILING:levels[j]=paragraph['level'] if types[j] not in REMOVED else None;j-=1
        j=hi-1
        while j>=lo and types[j] in TRAILING:levels[j]=paragraph['level'] if types[j] not in REMOVED else None;j-=1
    return levels

def resolve(chars,direction='auto',classes=None):
    """Return paragraph/embedding levels for a list of Unicode scalars."""
    original=list(classes) if classes is not None else [ucd.bidirectional(c) for c in chars]
    types=list(original);levels=[0]*len(types);paragraphs=[];start=0
    for i in range(len(types)):
        if types[i]=='B' or i==len(types)-1:
            end=i+1;base=1 if direction in ('rtl','RTL',1) else 0 if direction in ('ltr','LTR',0) else _auto(original,start,end)
            paragraphs.append({'start':start,'end':end,'level':base});start=end
    for paragraph in paragraphs:
        start,end,base=paragraph['start'],paragraph['end'],paragraph['level']
        stack=[(base,None,False,None)];overflow_isolate=overflow_embedding=valid_isolate=0;pairs={}
        # X1-X8. Entries: level, override, isolate, initiator index.
        for i in range(start,end):
            value=types[i];level,override,isolate,initiator=stack[-1];levels[i]=level
            if value in ('RLE','LRE','RLO','LRO'):
                odd=value in ('RLE','RLO');new=level+(2 if bool(level%2)==odd else 1)
                if new<=125 and not overflow_isolate and not overflow_embedding:
                    stack.append((new,'R' if value=='RLO' else 'L' if value=='LRO' else None,False,None))
                elif not overflow_isolate:overflow_embedding+=1
            elif value in ISOLATES:
                rtl=value=='RLI' or value=='FSI' and _auto(original,i+1,end,True)==1
                if override:types[i]=override
                new=level+(2 if bool(level%2)==rtl else 1)
                if new<=125 and not overflow_isolate and not overflow_embedding:
                    valid_isolate+=1;stack.append((new,None,True,i))
                else:overflow_isolate+=1
            elif value=='PDI':
                if overflow_isolate:overflow_isolate-=1
                elif valid_isolate:
                    overflow_embedding=0
                    while not stack[-1][2]:stack.pop()
                    initiator=stack[-1][3];pairs[initiator]=i;pairs[i]=initiator
                    stack.pop();valid_isolate-=1
                levels[i]=stack[-1][0]
                if stack[-1][1]:types[i]=stack[-1][1]
            elif value=='PDF':
                if not overflow_isolate:
                    if overflow_embedding:overflow_embedding-=1
                    elif not isolate and len(stack)>1:stack.pop()
            elif value=='B':levels[i]=base
            elif override and value!='BN':types[i]=override
        # X9, BD13/X10. Removed characters are excluded from level runs.
        indices=[i for i in range(start,end) if original[i] not in REMOVED]
        runs=[]
        for i in indices:
            if runs and levels[runs[-1][-1]]==levels[i]:runs[-1].append(i)
            else:runs.append([i])
        by_start={run[0]:run for run in runs};previous={i:indices[n-1] if n else None for n,i in enumerate(indices)};following={i:indices[n+1] if n+1<len(indices) else None for n,i in enumerate(indices)}
        sequences=[]
        for run in runs:
            if types[run[0]]=='PDI' and run[0] in pairs and types[pairs[run[0]]] in ISOLATES:continue
            seq=list(run);tail=run
            while types[tail[-1]] in ISOLATES and tail[-1] in pairs and pairs[tail[-1]] in by_start:
                tail=by_start[pairs[tail[-1]]];seq.extend(tail)
            before=previous[seq[0]];after=following[seq[-1]]
            sos='R' if max(levels[seq[0]],levels[before] if before is not None else base)%2 else 'L'
            eos='R' if max(levels[seq[-1]],levels[after] if after is not None and types[seq[-1]] not in ISOLATES else base)%2 else 'L'
            sequences.append((seq,sos,eos))
        for seq,sos,eos in sequences:
            embedding='R' if levels[seq[0]]%2 else 'L'
            # W1-W3. W2 must observe AL before W3 changes it to R.
            prev=sos;strong=sos
            for i in seq:
                if types[i]=='NSM':types[i]='ON' if prev in ISOLATES or prev=='PDI' else prev
                if types[i]=='EN' and strong=='AL':types[i]='AN'
                if types[i] in STRONG:strong=types[i]
                prev=types[i]
            for i in seq:
                if types[i]=='AL':types[i]='R'
            for n in range(1,len(seq)-1):
                i=seq[n];a,b=types[seq[n-1]],types[seq[n+1]]
                if a==b and (types[i]=='ES' and a=='EN' or types[i]=='CS' and a in ('EN','AN')):types[i]=a
            n=0
            while n<len(seq):
                if types[seq[n]]!='ET':n+=1;continue
                first=n
                while n<len(seq) and types[seq[n]]=='ET':n+=1
                if first and types[seq[first-1]]=='EN' or n<len(seq) and types[seq[n]]=='EN':
                    for j in seq[first:n]:types[j]='EN'
            strong=sos
            for i in seq:
                if types[i] in ('ET','ES','CS'):types[i]='ON'
                if types[i]=='EN' and strong=='L':types[i]='L'
                elif types[i] in STRONG:strong=types[i]
            # N0/BD16. Brackets have to remain neutral after overrides.
            openers=[];brackets=[]
            for n,i in enumerate(seq):
                if types[i] not in NEUTRAL:continue
                bracket=ucd.bracket(chars[i]) if classes is None else None
                if not bracket:continue
                other,kind=bracket;code=ucd.codepoint(chars[i]);canonical=0x3008 if code==0x2329 else 0x3009 if code==0x232a else code
                if kind=='o':
                    if len(openers)>=63:break
                    openers.append((canonical,n))
                elif kind=='c':
                    target=0x3008 if other==0x2329 else other
                    for k in range(len(openers)-1,-1,-1):
                        if openers[k][0]==target:brackets.append((openers[k][1],n));del openers[k:];break
            def strong_type(value):return 'R' if value in ('R','EN','AN') else 'L' if value=='L' else None
            for a,b in sorted(brackets):
                inside=set(strong_type(types[seq[j]]) for j in range(a+1,b));use=None
                if embedding in inside:use=embedding
                elif ('L' if embedding=='R' else 'R') in inside:
                    use=sos
                    for j in range(a-1,-1,-1):
                        value=strong_type(types[seq[j]])
                        if value:use=value;break
                if use:
                    for n in (a,b):
                        types[seq[n]]=use;j=n+1
                        while j<len(seq) and original[seq[j]]=='NSM':types[seq[j]]=use;j+=1
            n=0
            while n<len(seq):
                if types[seq[n]] not in NEUTRAL:n+=1;continue
                a=n
                while n<len(seq) and types[seq[n]] in NEUTRAL:n+=1
                before=strong_type(types[seq[a-1]]) if a else sos;after=strong_type(types[seq[n]]) if n<len(seq) else eos
                use=before if before==after else embedding
                for i in seq[a:n]:types[i]=use
        # I1/I2; paragraph L1. Line layout repeats L1 at its own boundaries.
        for i in range(start,end):
            if original[i] in REMOVED:levels[i]=None
            elif levels[i]%2:
                if types[i] in ('L','EN','AN'):levels[i]+=1
            elif types[i]=='R':levels[i]+=1
            elif types[i] in ('EN','AN'):levels[i]+=2
        for i in range(start,end):
            if original[i] in ('B','S') or i==end-1:
                j=i
                while j>=start and original[j] in TRAILING:
                    if levels[j] is not None:levels[j]=base
                    j-=1
    return {'levels':levels,'paragraphs':paragraphs,'types':original}
