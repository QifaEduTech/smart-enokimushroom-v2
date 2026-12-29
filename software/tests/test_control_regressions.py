"""Regression evidence for time precision, hysteresis and safe recovery control."""
import time
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateTable
from app import domain as d
from app.db import initialize,transaction,Batch,Record,records

@pytest.fixture
def clock(monkeypatch,tmp_path):
    initialize('sqlite:///'+str(tmp_path/'controls.sqlite'))
    value=SimpleNamespace(now=time.time())
    monkeypatch.setattr(d.time,'time',lambda:value.now)
    return value


def create(db,source='simulated',mode='AUTO'):
    batch=Batch(code='CONTROL',name='control regression',room='fixture',source=source,mode=mode,state={'outputs':{},'mode_version':1})
    db.add(batch);db.flush()
    d.add(db,'recipe',d.DEFAULT_RECIPE|{'hold_seconds':0},batch.id)
    return batch


def metrics(**overrides):
    return {'temperature':15,'humidity':85,'co2':900,'lux':0}|overrides


def test_mysql_epoch_timestamp_uses_double_precision():
    ddl=str(CreateTable(Record.__table__).compile(dialect=mysql.dialect()))
    assert 'at FLOAT(53)' in ddl or 'at DOUBLE' in ddl


def test_neutral_band_interrupts_continuous_hold(clock):
    with transaction() as db:
        b=create(db);d.add(db,'recipe',d.DEFAULT_RECIPE|{'hold_seconds':10},b.id)
        d.sample(db,b,metrics(humidity=65),'simulated','low-1')
        clock.now+=9;d.sample(db,b,metrics(humidity=77),'simulated','neutral')
        assert 'LOW_HUMIDITY' not in b.state['breaches']
        clock.now+=1;d.sample(db,b,metrics(humidity=65),'simulated','low-2')
        clock.now+=1;d.sample(db,b,metrics(humidity=65),'simulated','low-3')
        assert not records(db,'alarm',b.id)


def test_recurrence_is_a_new_open_alarm(clock):
    with transaction() as db:
        b=create(db)
        d.sample(db,b,metrics(co2=2200),'simulated','high')
        first=records(db,'alarm',b.id)[0]
        clock.now+=1;d.sample(db,b,metrics(),'simulated','normal')
        assert first.data['status']=='recovered'
        clock.now+=1;d.sample(db,b,metrics(co2=2200),'simulated','again')
        latest=records(db,'alarm',b.id)
        assert len(latest)==2 and latest[0].id!=first.id and latest[0].data['status']=='open'


def test_future_and_nonfinite_time_cannot_control(clock):
    with transaction() as db:
        b=create(db,mode='MANUAL')
        future=d.sample(db,b,metrics(),'simulated','future',clock.now+5)
        assert future.data['quality']=='FUTURE'
        with pytest.raises(HTTPException):d.new_command(db,b,'fan',50,'manual','test')
        d.add(db,'telemetry',metrics()|{'quality':'VALID'},b.id,at=clock.now+5)
        with pytest.raises(HTTPException):d.new_command(db,b,'fan',50,'manual','test')
        for stamp in (float('nan'),float('inf'),True,0):
            with pytest.raises(HTTPException):d.sample(db,b,metrics(),'simulated',str(stamp),stamp)


def test_recovered_output_produces_explicit_stop(clock):
    with transaction() as db:
        b=create(db)
        d.sample(db,b,metrics(co2=2200),'simulated','high')
        command=records(db,'command',b.id)[0]
        clock.now+=1;d.acknowledge(db,command,'succeeded','simulated')
        assert b.state['outputs']['fan']==70
        clock.now+=15;d.sample(db,b,metrics(),'simulated','normal')
        stop=records(db,'command',b.id)[0]
        assert stop.data['value']==0 and stop.data['status']=='dispatched'
        clock.now+=1;d.acknowledge(db,stop,'succeeded','simulated')
        assert b.state['outputs']['fan']==0


def test_simulation_does_not_rebound_immediately_after_stop(clock):
    with transaction() as db:
        b=create(db);b.scenario='HIGH_CO2';id=b.id
    d.tick()
    clock.now+=5;d.tick()
    clock.now+=5;d.tick()
    clock.now+=5;d.tick()  # cooldown elapsed -> stop command
    clock.now+=5;d.tick()  # stop acknowledged; slow residual drift begins
    clock.now+=5;d.tick()
    with transaction() as db:
        b=d.get_batch(db,id)
        commands=records(db,'command',id)
        assert len(commands)==2 and all(c.data['status']=='succeeded' for c in commands)
        assert b.state['outputs']['fan']==0
        assert records(db,'telemetry',id,1)[0].data['co2']<d.DEFAULT_RECIPE['co2_max']
        assert len(records(db,'alarm',id))==1


def test_replay_cannot_dispatch_hardware_control(clock):
    with transaction() as db:
        b=create(db,source='replay',mode='MANUAL')
        d.sample(db,b,metrics(),'replay','csv1')
        with pytest.raises(HTTPException):d.new_command(db,b,'fan',50,'manual','replay test')


def test_low_lux_rule_is_disabled_by_default(clock):
    with transaction() as db:
        b=create(db)
        d.sample(db,b,metrics(lux=0),'simulated','dark-1')
        clock.now+=5;d.sample(db,b,metrics(lux=0),'simulated','dark-2')
        clock.now+=20;d.sample(db,b,metrics(lux=0),'simulated','dark-3')
        assert [a.data['type'] for a in records(db,'alarm',b.id)]==[]
        assert records(db,'command',b.id)==[]


def test_low_lux_turns_light_on_then_off_with_hysteresis(clock):
    with transaction() as db:
        b=create(db)
        d.add(db,'recipe',d.DEFAULT_RECIPE|{'hold_seconds':0,'lux_min':100.0,'lux_recover':300.0},b.id)
        d.sample(db,b,metrics(lux=5),'simulated','dark')
        alarm=records(db,'alarm',b.id)[0]
        assert alarm.data['type']=='LOW_LUX' and alarm.data['reason']=='光照持续偏低；配方v1'
        command=records(db,'command',b.id)[0]
        assert command.data['device']=='light' and command.data['action']=='duty'
        assert command.data['params']=={'duty':70} and command.data['origin']=='recipe'
        d.acknowledge(db,command,'succeeded','simulated')
        assert b.state['outputs']['light']==70
        # 回差区间内既不算恢复也不重新计时
        clock.now+=1;d.sample(db,b,metrics(lux=150),'simulated','dim')
        assert d.active_alarm(db,b.id,'LOW_LUX') is alarm
        clock.now+=16;d.sample(db,b,metrics(lux=350),'simulated','bright')
        assert alarm.data['status']=='recovered'
        stop=records(db,'command',b.id)[0]
        assert stop.data['value']==0 and stop.data['reason']=='光照已达到恢复阈值，停止补光'
        assert [c.data['device'] for c in records(db,'command',b.id)]==['light','light']


def test_low_lux_in_manual_mode_only_alarms(clock):
    with transaction() as db:
        b=create(db,mode='MANUAL')
        d.add(db,'recipe',d.DEFAULT_RECIPE|{'hold_seconds':0,'lux_min':100.0,'lux_recover':300.0},b.id)
        d.sample(db,b,metrics(lux=0),'simulated','dark')
        assert [a.data['type'] for a in records(db,'alarm',b.id)]==['LOW_LUX']
        assert records(db,'command',b.id)==[]


def test_low_lux_rule_is_disabled_by_default(clock):
    with transaction() as db:
        b=create(db)
        d.sample(db,b,metrics(lux=0),'simulated','dark-1')
        clock.now+=5;d.sample(db,b,metrics(lux=0),'simulated','dark-2')
        clock.now+=20;d.sample(db,b,metrics(lux=0),'simulated','dark-3')
        assert [a.data['type'] for a in records(db,'alarm',b.id)]==[]
        assert records(db,'command',b.id)==[]


def test_low_lux_turns_light_on_then_off_with_hysteresis(clock):
    with transaction() as db:
        b=create(db)
        d.add(db,'recipe',d.DEFAULT_RECIPE|{'hold_seconds':0,'lux_min':100.0,'lux_recover':300.0},b.id)
        d.sample(db,b,metrics(lux=5),'simulated','dark')
        alarm=records(db,'alarm',b.id)[0]
        assert alarm.data['type']=='LOW_LUX' and alarm.data['reason']=='光照持续偏低；配方v1'
        command=records(db,'command',b.id)[0]
        assert command.data['device']=='light' and command.data['action']=='duty'
        assert command.data['params']=={'duty':70} and command.data['origin']=='recipe'
        d.acknowledge(db,command,'succeeded','simulated')
        assert b.state['outputs']['light']==70
        # 回差区间内既不算恢复也不重新计时
        clock.now+=1;d.sample(db,b,metrics(lux=150),'simulated','dim')
        assert d.active_alarm(db,b.id,'LOW_LUX') is alarm
        clock.now+=16;d.sample(db,b,metrics(lux=350),'simulated','bright')
        assert alarm.data['status']=='recovered'
        stop=records(db,'command',b.id)[0]
        assert stop.data['value']==0 and stop.data['reason']=='光照已达到恢复阈值，停止补光'
        assert [c.data['device'] for c in records(db,'command',b.id)]==['light','light']


def test_low_lux_in_manual_mode_only_alarms(clock):
    with transaction() as db:
        b=create(db,mode='MANUAL')
        d.add(db,'recipe',d.DEFAULT_RECIPE|{'hold_seconds':0,'lux_min':100.0,'lux_recover':300.0},b.id)
        d.sample(db,b,metrics(lux=0),'simulated','dark')
        assert [a.data['type'] for a in records(db,'alarm',b.id)]==['LOW_LUX']
        assert records(db,'command',b.id)==[]
