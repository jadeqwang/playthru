"""bvh2npz.py: BVH -> npz of world joint positions (metres, +Y up) with Mixamo names (for QA / gait analysis, not retargeting).
usage: bvh2npz.py IN.bvh OUT.npz [max_seconds] [--profile 100style|PROFILE.json] [--scale 0.01]
npz: names [J], pos [F][J][3], fps. Profile = {Mixamo name: BVH joint name}; default 100STYLE (centimetres)."""
import sys, json, numpy as np
args=[x for x in sys.argv[1:]]
def _opt(k,d):
    if k in args: i=args.index(k); v=args[i+1]; del args[i:i+2]; return v
    return d
PROFILE=_opt('--profile','100style'); UNIT=float(_opt('--scale','0.01'))
sys.argv=[sys.argv[0]]+args
def R(ax,a):
    c,s=np.cos(a),np.sin(a)
    return {'X':np.array([[1,0,0],[0,c,-s],[0,s,c]]),'Y':np.array([[c,0,s],[0,1,0],[-s,0,c]]),'Z':np.array([[c,-s,0],[s,c,0],[0,0,1]])}[ax]
tok=open(sys.argv[1]).read().split(); i=0; joints=[]; stack=[]
while tok[i]!='MOTION':
    t=tok[i]
    if t in ('ROOT','JOINT'): joints.append({'name':tok[i+1],'parent':stack[-1] if stack else -1,'ch':[],'end':None}); i+=2; continue
    if t=='End': joints.append({'name':joints[stack[-1]]['name']+'_End','parent':stack[-1],'ch':[],'end':True}); i+=2; continue
    if t=='{': stack.append(len(joints)-1)
    elif t=='}': stack.pop()
    elif t=='OFFSET': joints[stack[-1]]['off']=np.array(list(map(float,tok[i+1:i+4]))); i+=4; continue
    elif t=='CHANNELS': n=int(tok[i+1]); joints[stack[-1]]['ch']=tok[i+2:i+2+n]; i+=2+n; continue
    i+=1
nf=int(tok[i+2]); dt=float(tok[i+5]); vals=np.array(tok[i+6:],dtype=float).reshape(nf,-1)
maxs=float(sys.argv[3]) if len(sys.argv)>3 else 1e9; nf=min(nf,int(maxs/dt))
P=np.zeros((nf,len(joints),3))
for f in range(nf):
    v=vals[f]; k=0; G=[None]*len(joints)
    for j,J in enumerate(joints):
        loc=J['off'].copy(); M=np.eye(3)
        for c in J['ch']:
            if c.endswith('position'): loc['XYZ'.index(c[0])]=v[k]
            else: M=M@R(c[0],np.deg2rad(v[k]))
            k+=1
        if J['parent']<0: G[j]=(M,loc); P[f,j]=loc
        else:
            pm,pp=G[J['parent']]; G[j]=(pm@M,pp+pm@loc); P[f,j]=G[j][1]
names=[J['name'] for J in joints]
MAP_100STYLE={'Hips':'Hips','Spine':'Chest','Spine2':'Chest3','Neck':'Neck','Head':'Head','HeadTop_End':'Head_End','LeftArm':'LeftShoulder','RightArm':'RightShoulder',
 'LeftForeArm':'LeftElbow','RightForeArm':'RightElbow','LeftHand':'LeftWrist','RightHand':'RightWrist','LeftUpLeg':'LeftHip','RightUpLeg':'RightHip',
 'LeftLeg':'LeftKnee','RightLeg':'RightKnee','LeftFoot':'LeftAnkle','RightFoot':'RightAnkle','LeftToeBase':'LeftToe','RightToeBase':'RightToe','LeftToe_End':'LeftToe_End','RightToe_End':'RightToe_End'}
MAP=MAP_100STYLE if PROFILE=='100style' else json.load(open(PROFILE))
out=np.stack([P[:,names.index(MAP[n])] for n in MAP],1)*UNIT
np.savez(sys.argv[2],names=np.array(list(MAP)),pos=out,fps=1/dt)
print(sys.argv[1],out.shape,'fps',round(1/dt),'crown',round(float(np.percentile(out[:,5,1],90)),3))
