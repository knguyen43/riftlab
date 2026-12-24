"""Rune-copy grouping preserves every strategically different resource choice."""
import copy
import unittest

from riftbound_zero.game import Game,EXHAUST_RUNE,RECYCLE_RUNE,PAYMENT,MISC,PASS,SKIP
from riftlab_fastplay.choices import action_groups


def fresh():
    g=Game(17,{'record_trace':False,'battlefields':['Abandoned Hall','Sunken Temple']})
    g.stack=[];g.pending=[];g.events=[];g.decision=None
    g.pools=[{'energy':0,'calm':0,'chaos':0} for _ in range(2)]
    g.runes=[[{'domain':'calm','exhausted':False} for _ in range(3)],[]]
    return g


def energy(g,kind='payment',with_pass=False):
    options=[(EXHAUST_RUNE+i,'tap',{'type':'rune_energy','index':i}) for i,r in enumerate(g.runes[0]) if not r['exhausted']]
    if with_pass:options.insert(0,(PASS,'Pass priority',{'type':'pass'}))
    g.prompt(0,kind,options,{'then':[],'energy':1,'power':{},'rainbow':0} if kind=='payment' else {})


class RuneChoiceTests(unittest.TestCase):
    def test_same_domain_state_merges_in_original_order_without_mutation(self):
        g=fresh();energy(g)
        before=copy.deepcopy({k:v for k,v in g.__dict__.items() if k!='rng'})
        rng_before=g.rng.getstate()
        self.assertEqual(action_groups(g),((460,461,462),))
        self.assertEqual({k:v for k,v in g.__dict__.items() if k!='rng'},before)
        self.assertEqual(g.rng.getstate(),rng_before)
        self.assertEqual(g.legal(),[460,461,462])

    def test_domains_operations_and_ready_recycle_state_stay_distinct(self):
        g=fresh();g.runes[0]=[{'domain':'calm','exhausted':False},{'domain':'chaos','exhausted':False},{'domain':'calm','exhausted':True},{'domain':'calm','exhausted':False}]
        options=[(PASS,'Pass',{'type':'pass'})]
        for i,r in enumerate(g.runes[0]):
            if not r['exhausted']:options.append((EXHAUST_RUNE+i,'tap',{'type':'rune_energy','index':i}))
            options.append((RECYCLE_RUNE+i,'recycle',{'type':'rune_power','index':i}))
        g.prompt(0,'priority',options)
        self.assertEqual(action_groups(g),((PASS,),(460,463),(480,483),(461,),(481,),(482,)))
        flattened=[a for group in action_groups(g) for a in group]
        self.assertCountEqual(flattened,g.legal());self.assertEqual(len(flattened),len(set(flattened)))

    def test_pending_stack_event_and_context_rune_references_are_protected(self):
        for location in ('pending','stack','events','context','extra_state'):
            with self.subTest(location=location):
                g=fresh();energy(g);r=g.runes[0][0]
                item={'data':{'rune_targets':[{'player':0,'rune':r}]}}
                if location in ('pending','stack'):getattr(g,location).append(item)
                elif location=='events':g.events.append({'kind':'ready_chosen_runes','targets':[{'player':0,'rune':r}]})
                elif location=='context':g.decision['context']['then']=[{'kind':'resolve','item':item}]
                else:g.extra_state={'nested':({'choice':r},)}
                self.assertEqual(action_groups(g),((460,),(461,462)))

    def test_clone_preserves_rune_reference_protection_and_independence(self):
        g=fresh();energy(g);g.stack.append(g._item('peak_end',0,data={'rune_targets':[{'player':0,'rune':g.runes[0][0]}]}))
        h=g.clone()
        self.assertEqual(action_groups(h),((460,),(461,462)))
        target=h.stack[-1]['data']['rune_targets'][0]['rune']
        self.assertIs(target,h.runes[0][0]);self.assertIsNot(target,g.runes[0][0])

    def test_pass_and_readying_stop_are_independent_choices(self):
        g=fresh();energy(g,'priority',with_pass=True)
        self.assertEqual(action_groups(g),((PASS,),(460,461,462)))
        for r in g.runes[0]:r['exhausted']=True
        g._ready_runes_prompt(0,2)
        self.assertEqual(action_groups(g),((SKIP,),(MISC,MISC+1,MISC+2)))

    def test_floating_pool_payments_and_mixed_domain_order_are_not_merged(self):
        g=fresh();g.prompt(0,'payment',[(PAYMENT,'payCalm',{'exhaust':[],'recycle':[],'pool_after':{'energy':0,'calm':0,'chaos':1}}),(PAYMENT+1,'payChaos',{'exhaust':[],'recycle':[],'pool_after':{'energy':0,'calm':1,'chaos':0}})])
        self.assertEqual(action_groups(g),((PAYMENT,),(PAYMENT+1,)))
        g._rune_order(0,['calm','chaos'],[])
        self.assertEqual(action_groups(g),tuple((a,) for a in g.legal()))

    def test_unknown_or_cyclic_rune_metadata_fails_closed(self):
        for extra in (object(),float('nan')):
            g=fresh()
            for rune in g.runes[0]:rune['extra']=extra
            energy(g);self.assertEqual(action_groups(g),((460,),(461,),(462,)))
        g=fresh()
        for rune in g.runes[0]:rune['extra']=rune
        energy(g);self.assertEqual(action_groups(g),((460,),(461,),(462,)))

    def test_full_additional_rune_state_and_object_identity_are_respected(self):
        g=fresh();g.runes[0][0]['marker']=1;g.runes[0][1]['marker']=2;g.runes[0][2]['marker']=1
        energy(g);self.assertEqual(action_groups(g),((460,462),(461,)))
        g.runes[0][1]=g.runes[0][0]
        energy(g);self.assertEqual(action_groups(g),((460,),(461,),(462,)))

    def test_opaque_external_state_disables_grouping_and_cycles_do_not_hang(self):
        g=fresh();energy(g);g.extra=object()
        self.assertEqual(action_groups(g),((460,),(461,),(462,)))
        del g.extra;cycle=[];cycle.append(cycle);g.extra=cycle
        self.assertEqual(action_groups(g),((460,461,462),))

    def test_slot_backed_external_reference_is_protected(self):
        class Choice:
            __slots__=('rune',)
        g=fresh();energy(g);choice=Choice();choice.rune=g.runes[0][0];g.extra=choice
        self.assertEqual(action_groups(g),((460,),(461,462)))

    def test_same_class_actions_have_permutation_equivalent_aftermath(self):
        for operation in ('rune_energy','rune_power'):
            with self.subTest(operation=operation):
                g=fresh();g.prompt(0,'priority',[(EXHAUST_RUNE+i if operation=='rune_energy' else RECYCLE_RUNE+i,'resource',{'type':operation,'index':i}) for i in range(3)])
                group=action_groups(g)[0];states=[]
                for action in group:
                    h=g.clone();payload=next(v for a,_,v in h.decision['options'] if a==action)
                    h._window_action(0,payload)
                    states.append((sorted((r['domain'],r['exhausted']) for r in h.runes[0]),h.pools,h.rune_deck,h._known_rune_bottom,h._priority_passes,h._focus_passes,h._priority))
                self.assertTrue(all(s==states[0] for s in states))


if __name__=='__main__':unittest.main()
