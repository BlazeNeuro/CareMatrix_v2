// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";

/**
 * @title RequestLedger
 * @notice Immutable audit trail for emergency broadcast lifecycle events.
 *         Stores ONLY pseudonymous request/hospital bytes32 IDs, radius, and timestamps.
 *         Never stores patient identity or medical data.
 */
contract RequestLedger is AccessControl, ReentrancyGuard {
    bytes32 public constant RECORDER_ROLE = keccak256("RECORDER_ROLE");

    struct RequestAuditState {
        bool exists;
        bytes32 originHospitalId;
        bytes32 acceptedHospitalId;
        uint16 currentRadiusKm;
        bool closed;
        uint32 eventCount;
        uint256 lastUpdatedAt;
    }

    mapping(bytes32 => RequestAuditState) private _requests;

    event RequestRaised(
        bytes32 indexed requestId,
        bytes32 indexed hospitalId,
        uint16 initialRadiusKm,
        uint256 timestamp
    );

    event RadiusExpanded(
        bytes32 indexed requestId,
        bytes32 indexed hospitalId,
        uint16 newRadiusKm,
        uint256 timestamp
    );

    event RequestAccepted(
        bytes32 indexed requestId,
        bytes32 indexed respondingHospitalId,
        uint16 radiusKm,
        uint256 timestamp
    );

    event RequestClosed(
        bytes32 indexed requestId,
        bytes32 indexed hospitalId,
        uint256 timestamp
    );

    constructor(address admin, address recorder) {
        require(admin != address(0), "Invalid admin");
        require(recorder != address(0), "Invalid recorder");
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(RECORDER_ROLE, recorder);
    }

    function recordRequestRaised(
        bytes32 requestId,
        bytes32 hospitalId,
        uint16 initialRadiusKm,
        uint256 timestamp
    ) external onlyRole(RECORDER_ROLE) nonReentrant {
        require(requestId != bytes32(0), "Empty requestId");
        require(hospitalId != bytes32(0), "Empty hospitalId");
        require(!_requests[requestId].exists, "Request already recorded");

        uint256 ts = timestamp == 0 ? block.timestamp : timestamp;
        _requests[requestId] = RequestAuditState({
            exists: true,
            originHospitalId: hospitalId,
            acceptedHospitalId: bytes32(0),
            currentRadiusKm: initialRadiusKm,
            closed: false,
            eventCount: 1,
            lastUpdatedAt: ts
        });

        emit RequestRaised(requestId, hospitalId, initialRadiusKm, ts);
    }

    function recordRadiusExpanded(
        bytes32 requestId,
        bytes32 hospitalId,
        uint16 newRadiusKm,
        uint256 timestamp
    ) external onlyRole(RECORDER_ROLE) nonReentrant {
        require(requestId != bytes32(0), "Empty requestId");
        RequestAuditState storage st = _requests[requestId];
        if (!st.exists) {
            st.exists = true;
            st.originHospitalId = hospitalId;
        }
        uint256 ts = timestamp == 0 ? block.timestamp : timestamp;
        st.currentRadiusKm = newRadiusKm;
        st.eventCount += 1;
        st.lastUpdatedAt = ts;

        emit RadiusExpanded(requestId, hospitalId, newRadiusKm, ts);
    }

    function recordRequestAccepted(
        bytes32 requestId,
        bytes32 respondingHospitalId,
        uint16 radiusKm,
        uint256 timestamp
    ) external onlyRole(RECORDER_ROLE) nonReentrant {
        require(requestId != bytes32(0), "Empty requestId");
        require(respondingHospitalId != bytes32(0), "Empty respondingHospitalId");
        RequestAuditState storage st = _requests[requestId];
        if (!st.exists) {
            st.exists = true;
        }
        uint256 ts = timestamp == 0 ? block.timestamp : timestamp;
        st.acceptedHospitalId = respondingHospitalId;
        st.currentRadiusKm = radiusKm;
        st.eventCount += 1;
        st.lastUpdatedAt = ts;

        emit RequestAccepted(requestId, respondingHospitalId, radiusKm, ts);
    }

    function recordRequestClosed(
        bytes32 requestId,
        bytes32 hospitalId,
        uint256 timestamp
    ) external onlyRole(RECORDER_ROLE) nonReentrant {
        require(requestId != bytes32(0), "Empty requestId");
        RequestAuditState storage st = _requests[requestId];
        if (!st.exists) {
            st.exists = true;
            st.originHospitalId = hospitalId;
        }
        uint256 ts = timestamp == 0 ? block.timestamp : timestamp;
        st.closed = true;
        st.eventCount += 1;
        st.lastUpdatedAt = ts;

        emit RequestClosed(requestId, hospitalId, ts);
    }

    function getRequestProof(
        bytes32 requestId
    )
        external
        view
        returns (
            bool exists,
            bytes32 originHospitalId,
            bytes32 acceptedHospitalId,
            uint16 currentRadiusKm,
            bool closed,
            uint32 eventCount,
            uint256 lastUpdatedAt
        )
    {
        RequestAuditState memory st = _requests[requestId];
        return (
            st.exists,
            st.originHospitalId,
            st.acceptedHospitalId,
            st.currentRadiusKm,
            st.closed,
            st.eventCount,
            st.lastUpdatedAt
        );
    }
}
