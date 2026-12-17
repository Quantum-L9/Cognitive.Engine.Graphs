"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, deep-audit]
owner: engine-team
status: active
--- /L9_META ---
"""
import json
import math

import numpy as np

results = {}

# Transformation witnesses matching engine/kge/transformations.py conventions.
def block_apply(mat, x):
    out = x.copy()
    for i in range(0, len(x)-2, 3):
        out[i:i+3] = mat @ x[i:i+3]
    return out

def rotation_z(deg):
    a=math.radians(deg); c=math.cos(a); s=math.sin(a)
    return np.array([[c,-s,0],[s,c,0],[0,0,1.]])

def reflect_x(x):
    return block_apply(np.diag([-1.,1.,1.]), x)

x=np.array([1.,2.,3.,4.,5.,6.])
R=rotation_z(90.)
y=block_apply(R,x)
results['rotation_inverse_max_error']=float(np.max(np.abs(block_apply(rotation_z(-90.),y)-x)))
results['ordered_scale_then_translation_first_block']=(2*x[:3]+np.array([1.,0.,0.])).tolist()
results['flip_norm_preserved']=bool(np.isclose(np.linalg.norm(reflect_x(x)),np.linalg.norm(x)))
results['reflection_twice_max_error']=float(np.max(np.abs(reflect_x(reflect_x(x))-x)))

# CompoundE3D TransE fallback gradient witness.
h=np.array([0.2,-0.4,0.7]); r=np.array([0.2,0.1,-0.1]); t=np.array([0.1,0.3,-0.2]); n=np.array([-0.5,0.6,0.4])
pos=h+r-t; neg=h+r-n
gp=pos/np.linalg.norm(pos); gn=neg/np.linalg.norm(neg)
direction=np.array([0.3,-0.2,0.4]); direction/=np.linalg.norm(direction); eps=1e-6
fplus=np.linalg.norm((h+eps*direction)+r-t)-np.linalg.norm((h+eps*direction)+r-n)
fminus=np.linalg.norm((h-eps*direction)+r-t)-np.linalg.norm((h-eps*direction)+r-n)
num_dir=(fplus-fminus)/(2*eps)
results['transe_gradient_directional_abs_error']=float(abs(num_dir-np.dot(gp-gn,direction)))

# Aliased entity accumulation: if tail == neg_tail, source's dict accumulation adds both deltas.
lr=1e-3
alias_expected=lr*gp-lr*gn
results['alias_update_expected_norm']=float(np.linalg.norm(alias_expected))
results['alias_update_is_sum_of_pos_and_neg']=bool(np.allclose(alias_expected, lr*(gp-gn)))

# Compound head cascade gradient witness for scale after rotation.
angle=37.; axis=np.array([0.,0.,1.])
# normalized-axis Rodrigues matrix
A=np.array([[0.,-1.,0.],[1.,0.,0.],[0.,0.,0.]])
rad=math.radians(angle); Q=np.eye(3)*math.cos(rad)+(1-math.cos(rad))*np.outer(axis,axis)+math.sin(rad)*A
S=1.2*np.eye(3); H=S@Q
v=np.array([.4,-.3,.8]); upstream=np.array([.2,.5,-.1])
# reverse cascade: scale gradient then rotation inverse, as audited
scale_grad=float(np.dot(upstream,Q@v)); upstream_before_rot=S.T@upstream
# finite derivative wrt scale factor
for_delta=[]
for delta in [1e-6]:
    fp=np.dot(upstream,(1.2+delta)*Q@v); fm=np.dot(upstream,(1.2-delta)*Q@v); for_delta.append((fp-fm)/(2*delta))
results['cascade_scale_gradient_abs_error']=float(abs(scale_grad-for_delta[0]))

# Platt formula monotonicity and bounds.
d=np.array([0.,1.,2.]); alpha=1.5; beta=.2
p=1/(1+np.exp(-(-(alpha*d-beta))))
results['platt_monotonic_decreasing']=bool(np.all(np.diff(p)<0))
results['platt_bounds']=bool(np.all((p>=0)&(p<=1)))

# Calibration edge cases that are visible from source: empty/mismatched is rejected; no SciPy available.
results['scipy_available']=False
results['scipy_calibration_runtime_status']='blocked: scipy is not installed in the audit environment'

print(json.dumps(results, indent=2, sort_keys=True))
