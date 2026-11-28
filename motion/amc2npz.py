"""amc2npz.py: CMU ASF/AMC -> npz of world joint positions (metres, +Y up, 120 Hz) with Mixamo-style names (QA / gait analysis).
usage: amc2npz.py SUBJECT.asf CLIP.amc OUT.npz      npz: names [J], pos [F][J][3], fps.
ASF length unit -> metres via the ASF 'length' scale (inches x 0.0254), Euler order as AMCParser / transforms3d sxyz."""
import sys, numpy as np
def rx(a): c,s=np.cos(a),np.sin(a); return np.array([[1,0,0],[0,c,-s],[0,s,c]])
def ry(a): c,s=np.cos(a),np.sin(a); return np.array([[c,0,s],[0,1,0],[-s,0,c]])
def rz(a): c,s=np.cos(a),np.sin(a); return np.array([[c,-s,0],[s,c,0],[0,0,1]])
def eul(x,y,z): return rz(z)@ry(y)@rx(x)   # sxyz as AMCParser/transforms3d
def parse_asf(p):
    L=[l.strip() for l in open(p)]; bones={}; hier={}; i=0; scale=1.0
    while i<len(L):
        l=L[i]
        if l.startswith('length') and 'mass' not in l and ':bonedata' not in l and not bones and l.split()[0]=='length': scale=float(l.split()[1])
        if l=='begin' and ':hierarchy' not in L[i-1]:
            b={'dof':[]}; i+=1
            while L[i]!='end':
                t=L[i].split()
                if t[0]=='name': b['name']=t[1]
                elif t[0]=='direction': b['dir']=np.array(list(map(float,t[1:4])))
                elif t[0]=='length': b['len']=float(t[1])
                elif t[0]=='axis': b['axis']=np.deg2rad(list(map(float,t[1:4])))
                elif t[0]=='dof': b['dof']=t[1:]
                i+=1
            bones[b['name']]=b
        if l==':hierarchy':
            i+=2
            while L[i]!='end':
                t=L[i].split(); hier[t[0]]=t[1:]; i+=1
        i+=1
    return bones,hier,scale
def parse_amc(p):
    fr=[]; cur=None
    for l in open(p):
        l=l.strip()
        if not l or l[0] in '#:': continue
        if l.isdigit(): cur={}; fr.append(cur); continue
        t=l.split(); cur[t[0]]=list(map(float,t[1:]))
    return fr
bones,hier,lscale=parse_asf(sys.argv[1]); frames=parse_amc(sys.argv[2])
U=(1.0/lscale)*0.0254
for b in bones.values():
    b['C']=eul(*b['axis']); b['Ci']=b['C'].T
out={}
P=[]
for f in frames:
    rv=f['root']; pos={'root':np.array(rv[:3])}; mat={'root':eul(*np.deg2rad(rv[3:6]))}
    stack=['root']
    while stack:
        p=stack.pop()
        for c in hier.get(p,[]):
            b=bones[c]; v=f.get(c,[]); a=[0,0,0]
            for k,d in enumerate(b['dof']): a['xyz'.index(d[1])]=np.deg2rad(v[k])
            M=b['C']@eul(*a)@b['Ci']; mat[c]=mat[p]@M
            pos[c]=pos[p]+b['len']*(mat[c]@b['dir']); stack.append(c)
    P.append(pos)
MAP={'Hips':'root','LeftUpLeg':'lhipjoint','RightUpLeg':'rhipjoint','LeftLeg':'lfemur','RightLeg':'rfemur','LeftFoot':'ltibia','RightFoot':'rtibia',
 'LeftToeBase':'lfoot','RightToeBase':'rfoot','LeftToe_End':'ltoes','RightToe_End':'rtoes','Spine':'lowerback','Spine2':'upperback','Neck':'thorax',
 'Head':'upperneck','HeadTop_End':'head','LeftArm':'lclavicle','RightArm':'rclavicle','LeftForeArm':'lhumerus','RightForeArm':'rhumerus',
 'LeftHand':'lradius','RightHand':'rradius'}
names=list(MAP); pos=np.array([[P[i][MAP[n]] for n in names] for i in range(len(P))])*U
np.savez(sys.argv[3],names=np.array(names),pos=pos,fps=120.0)
print(sys.argv[2],pos.shape,'height',round(float(np.percentile(pos[:,names.index('HeadTop_End'),1]-pos[:,:,1].min(1),90)),3))
