"""Werte, die pro Aufbau angepasst werden: andere Spur, andere Kamera, anderer Raum.

Parameter der Algorithmen (Schwellwerte, Glättung usw.) bleiben in ihren Modulen.
"""

# Spur, auf der das Modell fährt, in Fahrtrichtung gesehen: "links" oder "rechts".
# Wird beim Einrichten der Strecke in track_map.json übernommen, weil das Polygon auf genau dieser
# Spur aufgenommen wird. Nach einer Änderung die Strecke neu einrichten.
LANE = "links"

# Kamera: Pfad, Index oder Name. None = Logitech Brio suchen
CAMERA_DEVICE = None
# Eine Auflösung für alles, damit Polygon und AprilTags dieselben Pixelkoordinaten haben.
# Nach einer Änderung die Strecke neu einrichten.
CAMERA_WIDTH_PX = 1280
CAMERA_HEIGHT_PX = 720
CAMERA_FPS = 60

# Für die Parallaxe-Korrektur, bei anderem Aufbau neu messen
CAMERA_HEIGHT_ABOVE_TRACK_CM = 108.0
DOT_HEIGHT_ABOVE_TRACK_CM = 2.0

# Farbbereich des blauen Punkts in HSV (OpenCV: H 0-179, S und V 0-255). Hängt vom Licht ab,
# in einem anderen Raum neu kalibrieren.
# Kalibriert für den dunkleren Punkt bei fester Belichtung von 3,9 ms (camera.DEFAULT_EXPOSURE).
# H oben und S unten mit Puffer: an einer Stelle der Strecke lag der Punkt bei H=118, S=116.
BLUE_DOT_HSV_LOW = (104, 90, 40)
BLUE_DOT_HSV_HIGH = (125, 255, 255)

# Farbbereich des pinken Punkts auf dem Player-Car, gemessen an 45 s Fahrt an der Bahn. Der Punkt liegt
# bei H=171 bis 176, V meist über 100. Der rote Lack direkt daneben ist nur wenig röter (H=177 bis 179)
# und dunkler (V um 90). Mit ihm im Bereich wächst er an den Punkt an, und der Schwerpunkt springt.
# Deshalb endet H bei 176 und V beginnt bei 100.
PINK_DOT_HSV_LOW = (168, 93, 100)
PINK_DOT_HSV_HIGH = (176, 255, 255)

# Player-Car: zweites Auto mit pinkem Punkt, das ein Besucher per Handregler auf der anderen Spur fährt.
# Bei True wird es zusätzlich gesucht, nur für seine Rundenzeiten. Der pinke Farbbereich oben schaltet
# nichts ein, er erspart nur das Kalibrieren bei jedem Start.
TRACK_PLAYER_CAR = True
