// n >= 11 时 i 走到 10，写 a[10] 越界；需要展开 11 轮，
// 初始展开界 8 内发现不了（UNKNOWN），迭代加深到 16 后 CONFIRMED（n = 11）。
int main(int n) {
  int a[10];
  int i;
  i = 0;
  while (i < n) {
    a[i] = 0;       //@ expect: bug
    i = i + 1;
  }
  return 0;
}
