import argparse
import time
import airsim

parser = argparse.ArgumentParser()
parser.add_argument("vehicles", type=int, choices=(1, 3))
count = parser.parse_args().vehicles
names = [f"Drone{i + 1}" for i in range(count)]
deadline = time.monotonic() + 90
while True:
    client = airsim.MultirotorClient(ip="127.0.0.1", timeout_value=5)
    try:
        if client.ping():
            break
    except Exception:
        if time.monotonic() >= deadline:
            raise
    if time.monotonic() >= deadline:
        raise TimeoutError("AirSim RPC did not respond")
    time.sleep(2)

client.client._timeout = 30
print("RPC", client.getClientVersion(), client.getServerVersion(), flush=True)
assert sorted(client.listVehicles()) == sorted(names), client.listVehicles()
time.sleep(4)
try:
    initial = {}
    for name in names:
        client.enableApiControl(True, vehicle_name=name)
        assert client.isApiControlEnabled(vehicle_name=name), name
        assert client.armDisarm(True, vehicle_name=name), name
        initial[name] = client.getMultirotorState(vehicle_name=name).kinematics_estimated.position
    for future in [client.moveByVelocityAsync(0, 0, -1.2, 2, vehicle_name=name) for name in names]:
        assert future.get() is True
    heights = {}
    for name in names:
        heights[name] = client.getMultirotorState(vehicle_name=name).kinematics_estimated.position.z_val
        print(name, "takeoff dz=", round(heights[name] - initial[name].z_val, 2), flush=True)
        assert heights[name] < initial[name].z_val - 0.5, name
    for future in [client.moveByVelocityZAsync(1, 0, heights[name], 2, vehicle_name=name) for name in names]:
        assert future.get() is True
    for name in names:
        position = client.getMultirotorState(vehicle_name=name).kinematics_estimated.position
        dx = position.x_val - initial[name].x_val
        dz = position.z_val - initial[name].z_val
        print(name, "dx=", round(dx, 2), "dz=", round(dz, 2), flush=True)
        assert dx > 0.5 and dz < -0.5, name
    for future in [client.landAsync(timeout_sec=20, vehicle_name=name) for name in names]:
        assert future.get() is True
    deadline = time.monotonic() + 15
    while True:
        telemetry = {}
        for name in names:
            state = client.getMultirotorState(vehicle_name=name)
            height = state.kinematics_estimated.position.z_val - initial[name].z_val
            speed = state.kinematics_estimated.linear_velocity.get_length()
            telemetry[name] = (height, speed, state.landed_state)
        if all(abs(height) <= 0.15 and speed <= 0.1 for height, speed, _ in telemetry.values()):
            break
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Landing telemetry outside tolerance: {telemetry}")
        time.sleep(0.25)
    for name, (height, speed, landed) in telemetry.items():
        print(name, f"landing dz={height:.2f} speed={speed:.2f} landed_state={landed}", flush=True)
        if landed != airsim.LandedState.Landed:
            print(name, "WARNING: Simulated position and speed indicate landing, but RPC still reports Flying.", flush=True)
finally:
    for name in names:
        try:
            client.armDisarm(False, vehicle_name=name)
            client.enableApiControl(False, vehicle_name=name)
        except Exception as exc:
            print("Cleanup", name, exc, flush=True)
print(f"PASS: {count} vehicle(s), measured control and landing", flush=True)






