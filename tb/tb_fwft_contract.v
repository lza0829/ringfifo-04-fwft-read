`timescale 1ns/1ps
// FWFT 契约演阵台：由 plusarg 选择激励类别与轮次，确定性种子。
//   +CID=0 写后立即读 WIR（单写即读 / 突发写读 / 背靠背 / 填满回绕）
//   +CID=1 连续写出 CW  （连续写满再连续读、半出队回落、交错、满态同拍读写）
//   +CID=2 空读抑制 ER  （空态连续空读、空读后再写再读、同拍空写空读）
//   +CID=3 邻档切换 XSW（R08<->R16<->R32 切换，浅环写后当拍窗全程成立）
// 每轮结尾打印 CONTRACT_RESULT，fail 来自 fwft_checker 的严格契约计数。
module tb_fwft_contract;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] depth_sel = 0;
    reg wr_en = 0;
    reg [7:0] wr_data = 0;
    reg rd_en = 0;
    wire full, almost_full, empty, almost_empty;
    wire [7:0] rd_data;
    wire [5:0] level;

    always #5 clk = ~clk;

    ring_fifo_top dut (
        .clk(clk), .rst_n(rst_n), .depth_sel(depth_sel),
        .wr_en(wr_en), .wr_data(wr_data), .full(full), .almost_full(almost_full),
        .rd_en(rd_en), .rd_data(rd_data), .empty(empty), .almost_empty(almost_empty),
        .level(level)
    );

    fwft_checker chk (
        .clk(clk), .rst_n(rst_n), .sel(depth_sel),
        .wr_en(wr_en), .wr_data(wr_data), .rd_en(rd_en), .rd_data(rd_data),
        .full(full), .empty(empty), .level(level)
    );

    integer cycle;
    integer cid, round_id, sel_arg, seed;
    reg [31:0] rng;
    reg [7:0] dbyte;
    integer t, b, j, k, K, H, R;

    task tick;
        begin
            @(posedge clk);
            #1;
            cycle = cycle + 1;
            $display("ROW %0d sel=%0d wr=%0d wd=%02h rd=%0d rdv=%02h full=%0d empty=%0d af=%0d ae=%0d lvl=%0d",
                cycle, depth_sel, wr_en, wr_data, rd_en, rd_data,
                full, empty, almost_full, almost_empty, level);
        end
    endtask

    task beat;
        input w;
        input [7:0] d;
        input r;
        begin
            wr_en = w; wr_data = d; rd_en = r;
            tick;
        end
    endtask

    task idle_beat;
        begin
            wr_en = 0; wr_data = 8'h00; rd_en = 0;
            tick;
        end
    endtask

    task reset_dut;
        begin
            rst_n = 0; wr_en = 0; rd_en = 0; wr_data = 0;
            repeat (3) tick;
            rst_n = 1;
            tick;
        end
    endtask

    function [7:0] rnd_byte;
        input integer mix;
        begin
            rng = rng * 32'd1103515245 + 32'd12345;
            rnd_byte = rng[7:0] ^ mix[7:0];
        end
    endfunction

    function integer depth_of_arg;
        input [1:0] s;
        begin
            if (s == 2'd0) depth_of_arg = 8;
            else if (s == 2'd1) depth_of_arg = 16;
            else depth_of_arg = 32;
        end
    endfunction

    initial begin
        cycle = 0;
        cid = 0; round_id = 1; sel_arg = 0; seed = 20261209;
        $value$plusargs("CID=%d", cid);
        $value$plusargs("ROUND=%d", round_id);
        $value$plusargs("SEL=%d", sel_arg);
        $value$plusargs("SEED=%d", seed);
        rng = seed[31:0];
        $display("SCENARIO cid=%0d round=%0d sel=%0d seed=%0d", cid, round_id, sel_arg, seed);

        if (cid == 3) begin
            // ---------- XSW：邻档切换，三档参考队列由监视器分别维护 ----------
            depth_sel = 2'd0;
            reset_dut;

            // 浅环写后立即读窗（切换前基线）
            beat(1'b1, 8'h01, 1'b0);
            beat(1'b0, 8'h00, 1'b1);
            beat(1'b1, 8'h02, 1'b0);
            beat(1'b0, 8'h00, 1'b1);
            idle_beat;

            // 切中环抽测：写 6、半出队回落 3（水位 3），再交错补 2 读 4
            depth_sel = 2'd1;
            for (j = 0; j < 6; j = j + 1) beat(1'b1, 8'h40 + j[7:0], 1'b0);
            for (j = 0; j < 3; j = j + 1) beat(1'b0, 8'h00, 1'b1);
            beat(1'b1, 8'h50, 1'b0);
            beat(1'b1, 8'h51, 1'b0);
            for (j = 0; j < 4; j = j + 1) beat(1'b0, 8'h00, 1'b1);
            idle_beat;

            // 切回浅环（不复位）：写 5 半出队回落 2 -> 水位 3，写后当拍窗逐笔成立
            depth_sel = 2'd0;
            for (j = 0; j < 5; j = j + 1) beat(1'b1, 8'h60 + j[7:0], 1'b0);
            for (j = 0; j < 2; j = j + 1) beat(1'b0, 8'h00, 1'b1);
            idle_beat; // 水位 3，队头 0x62 须当拍可见
            for (j = 0; j < 3; j = j + 1) beat(1'b0, 8'h00, 1'b1);

            // 切深环抽测
            depth_sel = 2'd2;
            for (j = 0; j < 10; j = j + 1) beat(1'b1, 8'h90 + j[7:0], 1'b0);
            for (j = 0; j < 4; j = j + 1) beat(1'b0, 8'h00, 1'b1);
            idle_beat;

            // 再切回浅环：写后当拍可见窗仍然成立（邻档不串）
            depth_sel = 2'd0;
            beat(1'b1, 8'h7E, 1'b0);
            beat(1'b0, 8'h00, 1'b1);
            idle_beat;
        end else begin
            depth_sel = sel_arg[1:0];
            reset_dut;
            K = depth_of_arg(depth_sel);

            if (cid == 0) begin
                // ---------- WIR：写后立即读 ----------
                // A) 单笔写 -> 立即读，重复 6 轮，数据由种子决定
                for (t = 0; t < 6; t = t + 1) begin
                    dbyte = rnd_byte(t + round_id * 17);
                    beat(1'b1, dbyte, 1'b0);
                    beat(1'b0, 8'h00, 1'b1);
                    idle_beat;
                end
                // B) 突发 Kb 笔写后连续读，3 组，长度随轮次/种子变化但不超深
                for (b = 0; b < 3; b = b + 1) begin
                    K = 2 + ((seed + round_id * 7 + b * 3) % (depth_of_arg(depth_sel) - 1));
                    for (j = 0; j < K; j = j + 1)
                        beat(1'b1, 8'h10 + ((j + b * 4 + round_id) % 20), 1'b0);
                    for (j = 0; j < K; j = j + 1) beat(1'b0, 8'h00, 1'b1);
                    idle_beat;
                end
                // C) 背靠背“写一拍、读一拍”，铺满整个环，验证逐笔当拍可见与顺序
                for (j = 0; j < depth_of_arg(depth_sel); j = j + 1) begin
                    beat(1'b1, 8'h20 + j[7:0], 1'b0);
                    beat(1'b0, 8'h00, 1'b1);
                end
                // D) 连续填满到满再连续排空（指针回绕），每笔写后窗都须成立
                for (j = 0; j < depth_of_arg(depth_sel); j = j + 1)
                    beat(1'b1, 8'h40 + j[7:0], 1'b0);
                for (j = 0; j < depth_of_arg(depth_sel); j = j + 1)
                    beat(1'b0, 8'h00, 1'b1);
                idle_beat;
            end else if (cid == 1) begin
                // ---------- CW：连续写出 / 连续读写 / 半出队回落 ----------
                // 1) 连续写出整环（不插读）
                for (j = 0; j < depth_of_arg(depth_sel); j = j + 1)
                    beat(1'b1, rnd_byte(j + round_id * 31), 1'b0);
                // 2) 连续读出，顺序必须与写入一致
                for (j = 0; j < depth_of_arg(depth_sel); j = j + 1)
                    beat(1'b0, 8'h00, 1'b1);
                idle_beat;

                // 3) 半出队回落：按档位取题面序列（R08 写5出2=3；R16 写10出7=3；R32 写20出8=12）
                if (depth_sel == 2'd0) begin H = 5;  R = 2;  end
                else if (depth_sel == 2'd1) begin H = 10; R = 7; end
                else begin H = 20; R = 8; end
                for (j = 0; j < H; j = j + 1) beat(1'b1, 8'h60 + j[7:0], 1'b0);
                for (j = 0; j < R; j = j + 1) beat(1'b0, 8'h00, 1'b1);
                idle_beat; // 回落态：水位 H-R，队头为第 R+1 笔

                // 4) 种子驱动的交错写读（含两写一读、满态同拍读写）
                for (t = 0; t < 10; t = t + 1) begin
                    k = (rng[3:0] % 3); // 0..2 次写
                    for (j = 0; j < k; j = j + 1)
                        beat(1'b1, rnd_byte(t * 5 + j), 1'b0);
                    beat(1'b0, 8'h00, 1'b1);
                    if (rng[7]) beat(1'b1, rnd_byte(t + 99), 1'b1); // 同拍写读
                end
                // 5) 满态同拍读写守恒：先填满
                while (level != depth_of_arg(depth_sel)) beat(1'b1, rnd_byte(77), 1'b0);
                beat(1'b1, 8'h55, 1'b1); // 满态同拍：读旧队头、写补同槽
                for (j = 0; j < depth_of_arg(depth_sel); j = j + 1) beat(1'b0, 8'h00, 1'b1);
                idle_beat;
            end else begin
                // ---------- ER：空读抑制 ----------
                // 1) 空态连续空读 4 拍
                repeat (4) beat(1'b0, 8'h00, 1'b1);
                idle_beat;
                // 2) 空读之后写 3 读 3：第一笔必须是 0x70，证明空读未推进指针
                for (j = 0; j < 3; j = j + 1) beat(1'b1, 8'h70 + j[7:0], 1'b0);
                for (j = 0; j < 3; j = j + 1) beat(1'b0, 8'h00, 1'b1);
                idle_beat;
                // 3) 再空读 3 拍
                repeat (3) beat(1'b0, 8'h00, 1'b1);
                // 4) 空态同拍给写+读：读抑制、写入账，下一拍读出 0xE5
                beat(1'b1, 8'hE5, 1'b1);
                beat(1'b0, 8'h00, 1'b1);
                idle_beat;
                // 5) 空读 -> 两写 -> 一读（消费 0x31）-> 再读（消费 0x32）-> 空读被抑制
                repeat (2) beat(1'b0, 8'h00, 1'b1);
                beat(1'b1, 8'h31, 1'b0);
                beat(1'b1, 8'h32, 1'b0);
                beat(1'b0, 8'h00, 1'b1);
                beat(1'b0, 8'h00, 1'b1);
                beat(1'b0, 8'h00, 1'b1); // 此时已空：抑制
                idle_beat;
                // 6) 复位后空读再来一轮
                reset_dut;
                repeat (3) beat(1'b0, 8'h00, 1'b1);
                idle_beat;
            end
        end

        // 收尾：再给一拍空闲，确保最后一条 VT/ROW 落盘
        idle_beat;
        $display("CONTRACT_RESULT cid=%0d round=%0d sel=%0d seed=%0d fail=%0d checks=%0d",
            cid, round_id, sel_arg, seed, chk.chk_fail, chk.chk_checks);
        $display("CONTRACT_DONE cid=%0d", cid);
        $finish;
    end
endmodule
