// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";

/**
 * @title ReportRegistry
 * @notice Anchors encrypted off-chain report SHA-256 digests with a hashed owner reference
 *         and timestamp. Never stores health records, filenames, or patient PII.
 */
contract ReportRegistry is AccessControl, ReentrancyGuard {
    bytes32 public constant REPORT_RECORDER_ROLE = keccak256("REPORT_RECORDER_ROLE");

    struct ReportAnchor {
        bool exists;
        bytes32 reportSha256;
        bytes32 ownerRefHash;
        bytes32 hospitalId;
        uint256 timestamp;
    }

    mapping(bytes32 => ReportAnchor) private _reports;

    event ReportRegistered(
        bytes32 indexed reportId,
        bytes32 reportSha256,
        bytes32 indexed ownerRefHash,
        bytes32 indexed hospitalId,
        uint256 timestamp
    );

    constructor(address admin, address recorder) {
        require(admin != address(0), "Invalid admin");
        require(recorder != address(0), "Invalid recorder");
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(REPORT_RECORDER_ROLE, recorder);
    }

    function registerReport(
        bytes32 reportId,
        bytes32 reportSha256,
        bytes32 ownerRefHash,
        bytes32 hospitalId,
        uint256 timestamp
    ) external onlyRole(REPORT_RECORDER_ROLE) nonReentrant {
        require(reportId != bytes32(0), "Empty reportId");
        require(reportSha256 != bytes32(0), "Empty reportSha256");
        require(ownerRefHash != bytes32(0), "Empty ownerRefHash");
        require(!_reports[reportId].exists, "Report already anchored");

        uint256 ts = timestamp == 0 ? block.timestamp : timestamp;
        _reports[reportId] = ReportAnchor({
            exists: true,
            reportSha256: reportSha256,
            ownerRefHash: ownerRefHash,
            hospitalId: hospitalId,
            timestamp: ts
        });

        emit ReportRegistered(reportId, reportSha256, ownerRefHash, hospitalId, ts);
    }

    function verifyReportHash(
        bytes32 reportId,
        bytes32 expectedSha256
    ) external view returns (bool) {
        ReportAnchor memory anchor = _reports[reportId];
        return anchor.exists && anchor.reportSha256 == expectedSha256;
    }

    function getReport(
        bytes32 reportId
    )
        external
        view
        returns (
            bool exists,
            bytes32 reportSha256,
            bytes32 ownerRefHash,
            bytes32 hospitalId,
            uint256 timestamp
        )
    {
        ReportAnchor memory anchor = _reports[reportId];
        return (
            anchor.exists,
            anchor.reportSha256,
            anchor.ownerRefHash,
            anchor.hospitalId,
            anchor.timestamp
        );
    }
}
