"""take2npz.py: playthru-take-v1 json (SMPL-22 world positions) -> npz with Mixamo names (QA / gait analysis). usage: take2npz.py TAKE.json OUT.npz"""
import sys, json, numpy as np
d=json.load(open(sys.argv[1])); n=d['names']; P=np.array(d['P'],float)
M={'Hips':'Pelvis','LeftUpLeg':'L_Hip','RightUpLeg':'R_Hip','LeftLeg':'L_Knee','RightLeg':'R_Knee','LeftFoot':'L_Ankle','RightFoot':'R_Ankle',
 'LeftToeBase':'L_Foot','RightToeBase':'R_Foot','Spine':'Spine1','Spine2':'Spine3','Neck':'Neck','Head':'Head','LeftArm':'L_Shoulder','RightArm':'R_Shoulder',
 'LeftForeArm':'L_Elbow','RightForeArm':'R_Elbow','LeftHand':'L_Wrist','RightHand':'R_Wrist','LeftShoulder':'L_Collar','RightShoulder':'R_Collar'}
np.savez(sys.argv[2],names=np.array(list(M)),pos=np.stack([P[:,n.index(M[k])] for k in M],1),fps=d['fps'])
print(sys.argv[1],P.shape)
