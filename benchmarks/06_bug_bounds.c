// x >= 10 时 a[x] 越界（区间分析已给出告警，SMT 给出反例 x = 10）。
int main(int x) {
  int a[10];
  int i;
  i = x;
  if (i >= 0) {
    a[i] = 1;        //@ expect: bug
  }
  return 0;
}
