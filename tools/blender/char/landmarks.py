"""Face landmarks (MediaPipe FaceLandmarker, 478 pts) for an image -> .npy of pixel coords.
usage: python landmarks.py model.task image.png out.npy [debug.png]"""
import sys, numpy as np, cv2
import mediapipe as mp
from mediapipe.tasks import python as mpp
from mediapipe.tasks.python import vision

def detect(model, path):
    opts = vision.FaceLandmarkerOptions(base_options=mpp.BaseOptions(model_asset_path=model), num_faces=1,
                                        min_face_detection_confidence=0.2, min_face_presence_confidence=0.2)
    det = vision.FaceLandmarker.create_from_options(opts)
    img = mp.Image.create_from_file(path)
    r = det.detect(img)
    if not r.face_landmarks:
        return None
    return np.array([[p.x * img.width, p.y * img.height, p.z * img.width] for p in r.face_landmarks[0]], np.float32)

if __name__ == "__main__":
    lm = detect(sys.argv[1], sys.argv[2])
    if lm is None:
        print("NO FACE"); sys.exit(2)
    np.save(sys.argv[3], lm)
    print("landmarks", lm.shape)
    if len(sys.argv) > 4:
        im = cv2.imread(sys.argv[2])
        for x, y, _ in lm:
            cv2.circle(im, (int(x), int(y)), 2, (0, 255, 0), -1)
        cv2.imwrite(sys.argv[4], im)
